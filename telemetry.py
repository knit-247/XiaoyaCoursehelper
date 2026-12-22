"""Transparent, opt-out anonymous telemetry and user feedback client for open-source distribution.

Privacy guarantees:
- Uses a purely random local UUID (install_id), NOT Windows MachineGuid or hardware IDs.
- Never collects student IDs, names, passwords, cookies, course titles, quiz stems, answers,
  DeepSeek API keys, OS usernames, or hostnames.
- Users can inspect the exact payload JSON and toggle telemetry off anytime in the desktop UI.
- Network failures are silently ignored so offline studying is never disrupted.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import secrets
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from models import VERSION
from updater import load_distribution_config, validate_url

ALLOWED_EVENT_TYPES = frozenset({
    'app_launch',
    'queue_sync',
    'task_completed',
    'quiz_used',
    'error_occurred',
})

FEEDBACK_CATEGORIES = {
    'bug_platform': '平台改版 / 运行报错',
    'feature': '功能建议',
    'school_request': '多校适配申请',
    'community': '使用交流 / 其他',
}

MAX_RESPONSE_BYTES = 32_768


def os_platform_label() -> str:
    sys_name = platform.system() or 'Windows'
    rel = platform.release() or ''
    return f'{sys_name} {rel}'.strip()[:32]


def classify_error(message: str) -> str:
    """Reduce arbitrary UI error text to a coarse, non-identifying error bucket."""
    text = (message or '').strip()
    if not text:
        return 'other_error'
    checks = [
        (('验证码', '安全验证'), 'login_challenge'),
        (('登录失败', '登录超时', '登录资料', '密码'), 'login_failed'),
        (('另一账号', '账号不一致', '身份不一致'), 'account_mismatch'),
        (('停滞', '未能播放', '视频已结束', '播放'), 'playback_stalled'),
        (('离页复查', '完成证据', '仍待办', '核实'), 'completion_unverified'),
        (('DeepSeek', 'API', '密钥'), 'deepseek_error'),
        (('题卷', '答题页', '测验'), 'quiz_read_failed'),
        (('专用浏览器', '页面被关闭', 'Edge'), 'browser_closed'),
        (('超时', '网络', '连接'), 'network_timeout'),
    ]
    for keywords, bucket in checks:
        if any(kw in text for kw in keywords):
            return bucket
    return 'other_error'


class TelemetryClient:
    """Manages local random install_id, opt-out preference, heartbeats, and feedback submission."""

    def __init__(
        self,
        data_dir: Path,
        *,
        telemetry_url: str | None = None,
        feedback_url: str | None = None,
        config_path: Path | None = None,
        http_opener=None,
    ):
        self.data_dir = Path(data_dir)
        self.state_path = self.data_dir / 'telemetry.json'
        self._explicit_telemetry_url = telemetry_url
        self._explicit_feedback_url = feedback_url
        self._config_path = config_path
        self._http_opener = http_opener
        self._last_error_code = ''
        self._state = self._load_or_init_state()

    def _load_or_init_state(self) -> dict:
        try:
            raw = json.loads(self.state_path.read_text(encoding='utf-8'))
            if isinstance(raw, dict) and isinstance(raw.get('install_id'), str) and raw['install_id'].startswith('inst_'):
                return {
                    'schema': 1,
                    'install_id': raw['install_id'][:40],
                    'enabled': bool(raw.get('enabled', True)),
                }
        except (OSError, ValueError):
            pass
        state = {
            'schema': 1,
            'install_id': 'inst_' + secrets.token_hex(12),
            'enabled': True,
        }
        self._save_state(state)
        return state

    def _save_state(self, state: dict) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            temp = self.state_path.with_suffix('.tmp')
            temp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            os.replace(temp, self.state_path)
        except OSError:
            pass

    @property
    def install_id(self) -> str:
        return self._state['install_id']

    @property
    def enabled(self) -> bool:
        return bool(self._state.get('enabled', True))

    def set_enabled(self, enabled: bool) -> dict:
        self._state['enabled'] = bool(enabled)
        self._save_state(self._state)
        return self.status()

    def reset_install_id(self) -> str:
        self._state['install_id'] = 'inst_' + secrets.token_hex(12)
        self._save_state(self._state)
        return self._state['install_id']

    def note_error(self, message: str) -> str:
        code = classify_error(message)
        self._last_error_code = code
        return code

    @property
    def last_error_code(self) -> str:
        return self._last_error_code

    def _resolve_url(self, explicit: str | None, field: str) -> str:
        if explicit is not None:
            return validate_url(explicit, allow_localhost=True) if explicit.strip() else ''
        cfg = load_distribution_config(self._config_path)
        raw = str(cfg.get(field) or '').strip()
        if not raw:
            return ''
        try:
            return validate_url(raw, allow_localhost=bool(cfg.get('_telemetry_from_env')))
        except ValueError:
            return ''

    def telemetry_url(self) -> str:
        return self._resolve_url(self._explicit_telemetry_url, 'telemetry_url')

    def feedback_url(self) -> str:
        return self._resolve_url(self._explicit_feedback_url, 'feedback_url')

    def status(self, *, school_id: str = 'example', access_mode: str = 'open') -> dict:
        cfg = load_distribution_config(self._config_path)
        return {
            'enabled': self.enabled,
            'install_id': self.install_id,
            'telemetry_configured': bool(self.telemetry_url()),
            'feedback_configured': bool(self.feedback_url()),
            'github_url': cfg.get('github_url', ''),
            'community_url': cfg.get('community_url', ''),
            'last_error_code': self._last_error_code,
            'sample_payload': self.preview_payload(school_id=school_id, access_mode=access_mode),
        }

    def preview_payload(self, *, school_id: str = 'example', access_mode: str = 'open') -> dict:
        return {
            'install_id': self.install_id,
            'app_version': VERSION,
            'os_platform': os_platform_label(),
            'school_id': school_id,
            'access_mode': access_mode,
            'events': [{'type': 'app_launch', 'dim': '', 'count': 1}],
        }

    def _post_json(self, url: str, payload: dict, *, timeout: float) -> tuple[int, dict]:
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        req = Request(
            url,
            data=body,
            headers={
                'Content-Type': 'application/json; charset=utf-8',
                'Accept': 'application/json',
                'User-Agent': f'XyaFlow/{VERSION}',
            },
            method='POST',
        )
        opener = self._http_opener or urlopen
        try:
            with opener(req, timeout=timeout) as resp:
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    return 502, {'ok': False, 'error': '服务端返回数据过大。'}
                data = json.loads(raw.decode('utf-8'))
                return int(getattr(resp, 'status', 200)), data if isinstance(data, dict) else {}
        except HTTPError as exc:
            status = int(getattr(exc, 'code', 500))
            try:
                raw = exc.read(MAX_RESPONSE_BYTES)
                data = json.loads(raw.decode('utf-8')) if raw else {}
            except Exception:
                data = {}
            finally:
                try:
                    exc.close()
                except Exception:
                    pass
            return status, data if isinstance(data, dict) else {}
        except (URLError, TimeoutError, OSError, UnicodeDecodeError, ValueError):
            return 0, {'ok': False, 'error': '暂时无法连接社区服务，不影响本地使用。'}

    def send_heartbeat(
        self,
        *,
        school_id: str = 'example',
        access_mode: str = 'open',
        events: list[dict] | None = None,
        timeout: float = 4.5,
    ) -> dict:
        if not self.enabled:
            return {'ok': False, 'skipped': True, 'reason': 'disabled'}
        url = self.telemetry_url()
        if not url:
            return {'ok': False, 'skipped': True, 'reason': 'unconfigured'}
        clean_events = []
        for item in (events or []):
            if not isinstance(item, dict):
                continue
            etype = str(item.get('type') or '').strip()
            if etype not in ALLOWED_EVENT_TYPES:
                continue
            dim = str(item.get('dim') or '').strip()[:40]
            try:
                cnt = max(1, min(500, int(item.get('count', 1))))
            except (TypeError, ValueError):
                cnt = 1
            clean_events.append({'type': etype, 'dim': dim, 'count': cnt})
        payload = {
            'install_id': self.install_id,
            'app_version': VERSION,
            'os_platform': os_platform_label(),
            'school_id': (school_id or 'example').strip()[:32],
            'access_mode': (access_mode or 'open').strip()[:16],
            'events': clean_events[:16],
        }
        status, data = self._post_json(url, payload, timeout=timeout)
        if status == 200 and data.get('ok'):
            return data
        return {'ok': False, 'status': status, 'error': data.get('error', '')}

    def submit_feedback(
        self,
        *,
        category: str,
        message: str,
        contact: str = '',
        school_id: str = 'example',
        error_code: str = '',
        timeout: float = 8.0,
    ) -> dict:
        cat = (category or 'community').strip()
        if cat not in FEEDBACK_CATEGORIES:
            return {'ok': False, 'error': '请选择正确的反馈分类。'}
        text = (message or '').strip()
        if len(text) < 4:
            return {'ok': False, 'error': '请至少填写 4 个字的反馈内容。'}
        if len(text) > 1000:
            return {'ok': False, 'error': '反馈内容请控制在 1000 字以内。'}
        url = self.feedback_url()
        if not url:
            return {'ok': False, 'error': '尚未配置公网反馈服务地址，可直接前往开源仓库提交 Issue。'}
        payload = {
            'install_id': self.install_id,
            'app_version': VERSION,
            'os_platform': os_platform_label(),
            'school_id': (school_id or 'example').strip()[:32],
            'category': cat,
            'message': text,
            'contact': (contact or '').strip()[:80],
            'error_code': (error_code or self._last_error_code or '').strip()[:40],
        }
        status, data = self._post_json(url, payload, timeout=timeout)
        if status == 200 and data.get('ok'):
            return data
        return {'ok': False, 'error': str(data.get('error') or '提交反馈失败，请稍后重试。')}
