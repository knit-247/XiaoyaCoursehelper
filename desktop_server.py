"""Local loopback-only HTTP + SSE server for the WebView2 desktop frontend."""
from __future__ import annotations

import hmac
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import queue
import secrets
import threading
from urllib.parse import parse_qs, urlsplit

from licensing import asset_path

MAX_BODY_BYTES = 262_144


class _QuietHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        import sys
        _, exc, _ = sys.exc_info()
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError)):
            return
        super().handle_error(request, client_address)


class LocalDesktopServer:
    """Serves assets/web/ and authenticated JSON/SSE endpoints on 127.0.0.1:0."""

    def __init__(self, controller, web_dir: Path | None = None):
        self.controller = controller
        self.web_dir = (web_dir or asset_path('web')).resolve()
        self.token = secrets.token_urlsafe(32)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    @property
    def url(self) -> str:
        return f'http://127.0.0.1:{self.port}/'

    def start(self) -> str:
        if self._server is not None:
            return self.url
        parent = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, format, *args):
                return  # Never log URLs, tokens, or payloads to stdout/stderr.

            def _origin_ok(self) -> bool:
                origin = self.headers.get('Origin')
                if not origin:
                    return True
                return origin in (f'http://127.0.0.1:{parent.port}', f'http://localhost:{parent.port}')

            def _host_ok(self) -> bool:
                host = (self.headers.get('Host') or '').strip().lower()
                return host in (f'127.0.0.1:{parent.port}', f'localhost:{parent.port}')

            def _token_ok(self, *, query_token: str = '') -> bool:
                provided = self.headers.get('X-Xiaoya-Token') or query_token or ''
                return bool(provided) and hmac.compare_digest(provided, parent.token)

            def _send_bytes(self, status: int, content_type: str, body: bytes):
                self.send_response(status)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('X-Frame-Options', 'DENY')
                self.send_header(
                    'Content-Security-Policy',
                    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                    "script-src 'self'; connect-src 'self'; font-src 'self' data:; frame-ancestors 'none'",
                )
                self.end_headers()
                self.wfile.write(body)

            def _send_json(self, status: int, data: dict):
                raw = json.dumps(data, ensure_ascii=False).encode('utf-8')
                self._send_bytes(status, 'application/json; charset=utf-8', raw)

            def _read_json(self) -> dict | None:
                try:
                    length = int(self.headers.get('Content-Length') or '0')
                except ValueError:
                    return None
                if length < 0 or length > MAX_BODY_BYTES:
                    return None
                if length == 0:
                    return {}
                raw = self.rfile.read(length)
                try:
                    parsed = json.loads(raw.decode('utf-8'))
                except (UnicodeDecodeError, ValueError):
                    return None
                return parsed if isinstance(parsed, dict) else None

            def _serve_static(self, rel_path: str):
                target = 'index.html' if rel_path in ('', '/') else rel_path.lstrip('/')
                if target == 'logo.svg':
                    svg = (parent.web_dir.parent / 'app.svg')
                    if svg.is_file():
                        self._send_bytes(HTTPStatus.OK, 'image/svg+xml; charset=utf-8', svg.read_bytes())
                        return
                if target == 'favicon.ico':
                    ico = (parent.web_dir.parent / 'app.ico')
                    if ico.is_file():
                        self._send_bytes(HTTPStatus.OK, 'image/x-icon', ico.read_bytes())
                        return
                try:
                    resolved = (parent.web_dir / target).resolve(strict=True)
                except OSError:
                    self._send_json(HTTPStatus.NOT_FOUND, {'ok': False, 'error': 'Not found'})
                    return
                if parent.web_dir not in resolved.parents and resolved != parent.web_dir:
                    self._send_json(HTTPStatus.FORBIDDEN, {'ok': False, 'error': 'Forbidden'})
                    return
                if resolved.name == 'index.html':
                    html = resolved.read_text(encoding='utf-8').replace('__XIAOYA_TOKEN__', parent.token)
                    self._send_bytes(HTTPStatus.OK, 'text/html; charset=utf-8', html.encode('utf-8'))
                    return
                mime, _ = mimetypes.guess_type(str(resolved))
                content_type = mime or 'application/octet-stream'
                if content_type.startswith(('text/', 'application/javascript', 'application/json', 'image/svg')):
                    content_type += '; charset=utf-8'
                self._send_bytes(HTTPStatus.OK, content_type, resolved.read_bytes())

            def _handle_sse(self, query_token: str):
                if not self._host_ok() or not self._origin_ok() or not self._token_ok(query_token=query_token):
                    self._send_json(HTTPStatus.FORBIDDEN, {'ok': False, 'error': 'Forbidden'})
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
                self.send_header('Cache-Control', 'no-cache')
                self.send_header('Connection', 'keep-alive')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                subscriber = parent.controller.subscribe()
                try:
                    initial = {'type': 'snapshot', 'data': parent.controller.snapshot()}
                    self.wfile.write(f"data: {json.dumps(initial, ensure_ascii=False)}\n\n".encode('utf-8'))
                    self.wfile.flush()
                    while not parent.controller.closing:
                        try:
                            event = subscriber.get(timeout=10.0)
                            frame = f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode('utf-8')
                            self.wfile.write(frame)
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b': keepalive\n\n')
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
                finally:
                    parent.controller.unsubscribe(subscriber)

            def do_GET(self):
                if not self._host_ok():
                    self._send_json(HTTPStatus.FORBIDDEN, {'ok': False, 'error': 'Forbidden'})
                    return
                parsed = urlsplit(self.path)
                path = parsed.path
                if path == '/api/events':
                    qs = parse_qs(parsed.query)
                    self._handle_sse((qs.get('token') or [''])[0])
                    return
                if path.startswith('/api/'):
                    if not self._origin_ok() or not self._token_ok():
                        self._send_json(HTTPStatus.FORBIDDEN, {'ok': False, 'error': 'Forbidden'})
                        return
                    if path == '/api/state':
                        self._send_json(HTTPStatus.OK, {'ok': True, 'snapshot': parent.controller.snapshot()})
                    elif path == '/api/login-settings':
                        self._send_json(HTTPStatus.OK, {'ok': True, 'login': parent.controller.get_login_settings()})
                    elif path == '/api/deepseek-settings':
                        self._send_json(HTTPStatus.OK, {'ok': True, 'deepseek': parent.controller.snapshot()['deepseek']})
                    elif path == '/api/license':
                        self._send_json(HTTPStatus.OK, {'ok': True, 'license': parent.controller.get_license_info()})
                    elif path == '/api/telemetry':
                        self._send_json(HTTPStatus.OK, {'ok': True, 'telemetry': parent.controller.get_telemetry_info()})
                    elif path == '/api/schools':
                        self._send_json(HTTPStatus.OK, {'ok': True, 'school': parent.controller.get_school_info()})
                    else:
                        self._send_json(HTTPStatus.NOT_FOUND, {'ok': False, 'error': 'Unknown API endpoint'})
                    return
                self._serve_static(path)

            def do_POST(self):
                if not self._host_ok() or not self._origin_ok() or not self._token_ok():
                    self._send_json(HTTPStatus.FORBIDDEN, {'ok': False, 'error': 'Forbidden'})
                    return
                body = self._read_json()
                if body is None:
                    self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'error': 'Invalid JSON payload'})
                    return
                path = urlsplit(self.path).path
                ctrl = parent.controller
                routes = {
                    '/api/setup/default': lambda b: ctrl.setup_use_default(),
                    '/api/setup/existing': lambda b: ctrl.setup_use_existing(b.get('path')),
                    '/api/license/activate': lambda b: ctrl.activate_license(
                        str(b.get('code') or ''),
                        str(b.get('device_label') or 'Windows 设备'),
                    ),
                    '/api/license/refresh': lambda b: ctrl.refresh_license_now(),
                    '/api/license/unbind': lambda b: ctrl.unbind_license(),
                    '/api/queue/login-read': lambda b: ctrl.command_login_read(),
                    '/api/queue/read': lambda b: ctrl.command_read(),
                    '/api/queue/edit': lambda b: ctrl.command_edit(str(b.get('action') or ''), b.get('ids')),
                    '/api/queue/start': lambda b: ctrl.command_start_selected(
                        b.get('ids'), b.get('speed', 4), bool(b.get('experimental', False)),
                        preview=bool(b.get('preview', False)),
                    ),
                    '/api/queue/start-from': lambda b: ctrl.command_start_from(
                        b.get('ids'), b.get('speed', 4), bool(b.get('experimental', False)),
                    ),
                    '/api/queue/resume': lambda b: ctrl.command_resume(
                        b.get('speed', 4), bool(b.get('experimental', False)),
                    ),
                    '/api/history/review': lambda b: ctrl.command_review_completed(b.get('ids')),
                    '/api/account/rebind': lambda b: ctrl.command_rebind_account(),
                    '/api/worker/stop': lambda b: ctrl.command_stop(),
                    '/api/login-settings/save': lambda b: ctrl.save_login(
                        str(b.get('username') or ''),
                        str(b.get('password') or ''),
                        bool(b.get('enabled', True)),
                        keep_existing_password=bool(b.get('keep_existing_password', False)),
                    ),
                    '/api/login-settings/switch': lambda b: ctrl.switch_login(
                        str(b.get('username') or ''),
                        str(b.get('password') or ''),
                        bool(b.get('enabled', True)),
                    ),
                    '/api/login-settings/clear': lambda b: ctrl.clear_login(),
                    '/api/quiz/tasks': lambda b: ctrl.command_quiz_tasks(),
                    '/api/quiz/open': lambda b: ctrl.command_quiz_open(str(b.get('uid') or '')),
                    '/api/quiz/read': lambda b: ctrl.command_quiz_read(bound=bool(b.get('bound', False))),
                    '/api/quiz/answer': lambda b: ctrl.command_quiz_answer(
                        str(b.get('mode') or ''), b.get('ids'),
                    ),
                    '/api/deepseek-settings/save': lambda b: ctrl.save_deepseek_settings(
                        str(b.get('api_key') or ''),
                        str(b.get('model') or ''),
                        b.get('batch_size', 12),
                        b.get('concurrency', 2),
                        b.get('timeout', 35),
                        keep_existing_key=bool(b.get('keep_existing_key', False)),
                    ),
                    '/api/updates/check': lambda b: ctrl.check_updates_now(),
                    '/api/school/select': lambda b: ctrl.set_school(str(b.get('school_id') or '')),
                    '/api/telemetry/toggle': lambda b: ctrl.set_telemetry_enabled(bool(b.get('enabled', True))),
                    '/api/telemetry/reset-id': lambda b: ctrl.reset_telemetry_id(),
                    '/api/feedback/submit': lambda b: ctrl.submit_feedback(
                        str(b.get('category') or 'community'),
                        str(b.get('message') or ''),
                        str(b.get('contact') or ''),
                        include_error_code=bool(b.get('include_error_code', True)),
                    ),
                    '/api/system/open-url': lambda b: ctrl.open_external_url(str(b.get('url') or '')),
                    '/api/system/open-data-dir': lambda b: ctrl.open_data_dir(),
                }
                action = routes.get(path)
                if action is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {'ok': False, 'error': 'Unknown API endpoint'})
                    return
                result = action(body)
                self._send_json(HTTPStatus.OK, result)

        self._server = _QuietHTTPServer(('127.0.0.1', 0), Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True, name='XiaoyaLocalWebServer')
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except OSError:
                pass
            self._server = None
