"""Tests for the WebView2 desktop controller, loopback server, updater, and frontend DOM."""
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from desktop_controller import DesktopController
from desktop_server import LocalDesktopServer
from licensing import LicenseManager, issue_license
from local_data import LocalDataStore
from models import Task, VERSION
from updater import check_for_updates, is_newer_version, validate_url
from worker import Worker


def _make_keypair(root: Path):
    private = Ed25519PrivateKey.generate()
    pub_path = root / 'pub.pem'
    pub_path.write_bytes(
        private.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    return private, pub_path


class UpdaterTests(unittest.TestCase):
    def test_version_comparison_and_url_validation(self):
        self.assertTrue(is_newer_version('0.8.0', '0.7.6'))
        self.assertTrue(is_newer_version('v0.10.0', '0.9.9'))
        self.assertFalse(is_newer_version('0.7.6', '0.7.6'))
        self.assertFalse(is_newer_version('0.7.5', '0.7.6'))
        self.assertEqual(validate_url('https://example.com/version.json'), 'https://example.com/version.json')
        with self.assertRaises(ValueError):
            validate_url('http://example.com/version.json')
        with self.assertRaises(ValueError):
            validate_url('javascript:alert(1)')

    def test_unconfigured_update_returns_clean_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / 'distribution.json'
            cfg.write_text(json.dumps({'schema': 1, 'update_url': '', 'portal_url': ''}), encoding='utf-8')
            with patch.dict(os.environ, {'XIAOYA_UPDATE_URL': '', 'XIAOYA_PORTAL_URL': ''}):
                res = check_for_updates('0.7.6', config_path=cfg)
        self.assertEqual(res['status'], 'unconfigured')
        self.assertEqual(res['current_version'], '0.7.6')

    def test_update_check_fetches_manifest_and_detects_newer_release(self):
        manifest = {
            'schema': 1,
            'latest_version': '0.8.0',
            'released_at': '2026-12-15',
            'installer_name': 'XiaoyaCourseHelper-Setup-v0.8.0.exe',
            'download_url': 'https://example.com/downloads/XiaoyaCourseHelper-Setup-v0.8.0.exe',
            'portal_url': 'https://example.com/',
            'sha256': 'a' * 64,
            'size_mb': 42.3,
            'announcement': '测试公告',
            'changelog': ['全新 WebView2 界面'],
        }

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):
                raw = json.dumps(manifest).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        server = HTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f'http://127.0.0.1:{server.server_address[1]}/version.json'
            with patch.dict(os.environ, {'XIAOYA_UPDATE_URL': url}):
                res = check_for_updates('0.7.6')
        finally:
            server.shutdown()
            server.server_close()

        self.assertEqual(res['status'], 'update_available')
        self.assertEqual(res['latest_version'], '0.8.0')
        self.assertEqual(res['sha256'], 'a' * 64)
        self.assertEqual(res['announcement'], '测试公告')
        self.assertEqual(res['changelog'], ['全新 WebView2 界面'])


class DesktopControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.private, self.pub_path = _make_keypair(self.root)
        self.machine = 'XYA-1111-2222-3333-4444-5555-6666'
        self.store = LocalDataStore(self.root / 'localappdata', machine_provider=lambda: self.machine,
                                    public_key_path=self.pub_path)

    def _license_factory(self, program_dir, *, data_dir=None):
        return LicenseManager(program_dir, self.pub_path, lambda: self.machine, data_dir=data_dir)

    def _make_worker(self, data_dir):
        worker = Worker(data_dir)
        worker.start = Mock()
        return worker

    def test_first_run_setup_to_license_to_workspace_lifecycle(self):
        ctrl = DesktopController(
            instance=1,
            program_dir=self.root / 'prog',
            local_store=self.store,
            worker_factory=self._make_worker,
            license_factory=self._license_factory,
            auto_check_updates=False,
            auto_send_telemetry=False,
            access_mode='license',
        )
        self.addCleanup(ctrl.shutdown)
        self.assertEqual(ctrl.stage, 'setup_data')

        res = ctrl.setup_use_default()
        self.assertTrue(res['ok'])
        self.assertEqual(ctrl.stage, 'license')
        self.assertEqual(ctrl.get_license_info()['machine_code'], self.machine)

        bad = ctrl.activate_license('invalid-code')
        self.assertFalse(bad['ok'])
        self.assertEqual(ctrl.stage, 'license')

        code = issue_license(self.private, self.machine, name='test')
        good = ctrl.activate_license(code)
        self.assertTrue(good['ok'])
        self.assertEqual(ctrl.stage, 'workspace')
        ctrl.worker.start.assert_called_once()

    def test_workspace_secrets_are_never_exposed_and_rules_are_enforced(self):
        data_dir = self.store.use_default()
        mgr = self._license_factory(self.root, data_dir=data_dir)
        mgr.activate(issue_license(self.private, self.machine))

        ctrl = DesktopController(
            instance=1,
            data_dir=data_dir,
            program_dir=self.root,
            local_store=self.store,
            worker_factory=self._make_worker,
            license_factory=self._license_factory,
            auto_check_updates=False,
        )
        self.addCleanup(ctrl.shutdown)
        self.assertEqual(ctrl.stage, 'workspace')

        # 1. Login read prompts settings when no credentials exist
        r = ctrl.command_login_read()
        self.assertFalse(r['ok'])
        self.assertTrue(r.get('needs_login_settings'))

        # 2. Saving login encrypts & auto-resumes login_read without exposing password
        saved = ctrl.save_login('student01', 'TopSecretPass!99', True)
        self.assertTrue(saved['ok'])
        self.assertTrue(saved['resumed'])
        self.assertEqual(ctrl.worker.commands.get_nowait(), ('login_read', None))
        snap_text = json.dumps(ctrl.snapshot(), ensure_ascii=False)
        self.assertNotIn('TopSecretPass!99', snap_text)

        # Finish busy state
        ctrl.process_worker_event('busy', False)

        # 3. Changing username via plain save must require explicit switch
        blocked = ctrl.save_login('student02', 'OtherPass', True)
        self.assertFalse(blocked['ok'])
        self.assertIn('切换账号并登录', blocked['error'])

        # 4. Speed rules: 4x allowed without experimental, 8x blocked without experimental
        pending = Task('第一章.mp4', '测试课程', kind='自主观看')
        ctrl.process_worker_event('queue', {
            'tasks': [dict(asdict(pending), uid=pending.uid, playable=pending.playable, done=pending.done)],
            'current_id': pending.uid,
        })
        self.assertFalse(ctrl.command_start_selected([pending.uid], 8, False)['ok'])
        self.assertTrue(ctrl.command_start_selected([pending.uid], 4, False)['ok'])
        self.assertEqual(ctrl.worker.commands.get_nowait(), ('run', ([pending.uid], 4.0, False, False)))
        ctrl.process_worker_event('busy', False)

        # 5. DeepSeek settings never leak raw API key and unconfigured quiz prompts settings
        ctrl.process_worker_event('quiz', {
            'paper_id': 'p1',
            'title': '合成测验',
            'state': '已读取',
            'questions': [
                {'id': 'q1', 'ordinal': 1, 'kind': 'single_choice', 'stem': '测试题干',
                 'options': ['A', 'B'], 'answer': '', 'state': '待读取建议', 'blank_count': 0}
            ],
        })
        need_key = ctrl.command_quiz_answer('quiz_fast', [])
        self.assertFalse(need_key['ok'])
        self.assertTrue(need_key.get('needs_deepseek_settings'))

        ds_res = ctrl.save_deepseek_settings('sk-secret-key-1234567890', 'deepseek-flash', 12, 2, 35)
        self.assertTrue(ds_res['ok'])
        self.assertTrue(ds_res['deepseek']['configured'])
        self.assertNotIn('sk-secret-key-1234567890', json.dumps(ctrl.snapshot(), ensure_ascii=False))
        self.assertIn('••••', ds_res['deepseek']['masked_key'])

        fast_res = ctrl.command_quiz_answer('quiz_fast', ['q1'])
        self.assertTrue(fast_res['ok'])
        self.assertEqual(ctrl.worker.commands.get_nowait(), ('quiz_fast', ['q1']))


class LocalDesktopServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        private, pub_path = _make_keypair(self.root)
        machine = 'XYA-AAAA-BBBB-CCCC-DDDD-EEEE-FFFF'
        store = LocalDataStore(self.root / 'localappdata', machine_provider=lambda: machine, public_key_path=pub_path)
        data_dir = store.use_default()
        LicenseManager(self.root, pub_path, lambda: machine, data_dir=data_dir).activate(issue_license(private, machine))

        def make_worker(d):
            w = Worker(d)
            w.start = Mock()
            return w

        self.ctrl = DesktopController(
            instance=1,
            data_dir=data_dir,
            program_dir=self.root,
            local_store=store,
            worker_factory=make_worker,
            license_factory=lambda p, data_dir=None: LicenseManager(p, pub_path, lambda: machine, data_dir=data_dir),
            auto_check_updates=False,
        )
        self.addCleanup(self.ctrl.shutdown)
        self.server = LocalDesktopServer(self.ctrl)
        self.url = self.server.start()
        self.addCleanup(self.server.stop)

    def test_token_and_origin_protection(self):
        # Index injects session token
        html = urlopen(self.url, timeout=3).read().decode('utf-8')
        self.assertIn(self.server.token, html)

        # Missing token rejected
        with self.assertRaises(HTTPError) as ctx:
            urlopen(self.url + 'api/state', timeout=3)
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        # Foreign origin rejected even with valid token
        req = Request(self.url + 'api/state', headers={
            'X-Xiaoya-Token': self.server.token,
            'Origin': 'https://evil.example',
        })
        with self.assertRaises(HTTPError) as ctx2:
            urlopen(req, timeout=3)
        self.assertEqual(ctx2.exception.code, 403)
        ctx2.exception.close()

        # Valid token succeeds
        ok_req = Request(self.url + 'api/state', headers={'X-Xiaoya-Token': self.server.token})
        data = json.loads(urlopen(ok_req, timeout=3).read().decode('utf-8'))
        self.assertTrue(data['ok'])
        self.assertEqual(data['snapshot']['stage'], 'workspace')

    def test_frontend_renders_cleanly_in_headless_browser(self):
        """Verify modern UI renders with zero JS errors and zero overflow across viewports."""
        from playwright.sync_api import sync_playwright

        # Populate realistic synthetic data
        pending = [
            Task('1.1 马克思主义的创立与发展.mp4', '马克思主义基本原理', kind='自主观看', progress=42.5, state='待处理'),
            Task('1.2 课堂延伸阅读.pdf', '马克思主义基本原理', kind='自主观看', progress=0.0, state='待处理'),
        ]
        done_task = Task('绪论导学.mp4', '马克思主义基本原理', kind='自主观看', state='已完成',
                         evidence='合成平台记录', completed_at='2026-12-14T10:30:00+08:00',
                         exit_verified_at='2026-12-14T10:31:00+08:00')
        self.ctrl.process_worker_event('queue', {
            'tasks': [dict(asdict(t), uid=t.uid, playable=t.playable, done=t.done) for t in (*pending, done_task)],
            'current_id': pending[0].uid,
        })
        self.ctrl.process_worker_event('quiz_tasks', [
            {'uid': 'qz1', 'title': '第一章章节测验', 'course': '马克思主义基本原理', 'kind': '测验'},
        ])
        self.ctrl.process_worker_event('quiz', {
            'paper_id': 'paper-1',
            'title': '第一章章节测验',
            'state': '待人工核对与提交',
            'questions': [
                {'id': 'q1', 'ordinal': 1, 'kind': 'single_choice',
                 'stem': '20世纪70年代末，中国共产党召开的哪次会议作出了实行改革开放的历史性决策？',
                 'options': ['A. 中共七届二中全会', 'B. 中共十二大', 'C. 中共十一届三中全会', 'D. 中共十三大'],
                 'answer': 'C. 中共十一届三中全会', 'state': '已填写并回读', 'blank_count': 0},
                {'id': 'q2', 'ordinal': 2, 'kind': 'fill_blank',
                 'stem': '实践是检验真理的唯一标准，实践具有客观物质性、自觉能动性和____。',
                 'options': [], 'answer': '社会历史性', 'state': '已生成建议', 'blank_count': 1},
            ],
        })
        self.ctrl.update_info = {
            'status': 'update_available',
            'current_version': '0.7.6',
            'latest_version': '0.8.0',
            'download_url': 'https://example.com/downloads/XiaoyaCourseHelper-Setup-v0.8.0.exe',
            'portal_url': 'https://example.com/',
            'sha256': 'b' * 64,
            'changelog': ['全新 WebView2 桌面端', '标准安装包无损覆盖升级'],
            'message': '发现新版本 v0.8.0',
        }

        console_errors = []
        page_errors = []
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1260, 'height': 830})
            page.on('console', lambda msg: console_errors.append(msg.text) if msg.type == 'error' else None)
            page.on('pageerror', lambda err: page_errors.append(str(err)))
            page.goto(self.url, wait_until='networkidle')
            page.wait_for_selector('#stage-workspace:not(.hidden)')

            # Update banner visible & pending rows rendered
            self.assertTrue(page.locator('#update-banner').is_visible())
            self.assertEqual(page.locator('#pending-tbody tr').count(), 2)
            self.assertEqual(page.locator('#nav-count-history').inner_text().strip(), '1')

            # Switch to AI Quiz -> Current Paper -> verify full AI suggestion is visible without clipping
            page.click('button[data-page="quiz"]')
            page.click('#tab-quiz-paper')
            page.wait_for_selector('#quiz-subview-paper:not(.hidden)')
            self.assertIn('中共十一届三中全会', page.locator('#question-detail-body').inner_text())

            # Open login modal, test dark mode toggle & verify no horizontal overflow even at 960x640
            page.click('#btn-login-settings')
            page.wait_for_selector('#modal-login:not(.hidden)')
            page.keyboard.press('Escape')
            page.click('#btn-theme-toggle')
            self.assertEqual(page.evaluate('document.documentElement.getAttribute("data-theme")'), 'dark')
            page.set_viewport_size({'width': 960, 'height': 640})
            overflow = page.evaluate('document.documentElement.scrollWidth > document.documentElement.clientWidth')
            self.assertFalse(overflow)
            browser.close()

        self.assertEqual(console_errors, [])
        self.assertEqual(page_errors, [])

    def test_public_download_portal_loads_manifest_without_errors(self):
        from functools import partial
        from http.server import SimpleHTTPRequestHandler
        from playwright.sync_api import sync_playwright

        site_dir = Path(__file__).resolve().parents[1] / 'site'
        handler = partial(SimpleHTTPRequestHandler, directory=str(site_dir))

        class QuietHandler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(site_dir), **kwargs)

            def log_message(self, *args):
                return

        server = HTTPServer(('127.0.0.1', 0), QuietHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        console_errors = []
        page_errors = []
        try:
            url = f'http://127.0.0.1:{server.server_address[1]}/'
            with sync_playwright() as p:
                browser = p.chromium.launch(channel='msedge', headless=True)
                page = browser.new_page(viewport={'width': 1280, 'height': 840})
                page.on('console', lambda msg: console_errors.append(msg.text) if msg.type == 'error' else None)
                page.on('pageerror', lambda err: page_errors.append(str(err)))
                page.goto(url, wait_until='networkidle')
                self.assertIn('XyaFlow', page.title())
                self.assertIn(f'v{VERSION}', page.locator('#hero-version').inner_text())
                self.assertGreaterEqual(page.locator('#cl-list li').count(), 2)
                self.assertIn(f'Setup-v{VERSION}.exe', page.locator('#btn-primary-download').get_attribute('href') or '')
                # Verify live interactive vector workbench demo (scene switch + light/dark toggle)
                self.assertTrue(page.locator('#demo-window').is_visible())
                self.assertEqual(page.locator('#demo-window').get_attribute('data-theme'), 'light')
                page.click('#demo-theme-switch')
                self.assertEqual(page.locator('#demo-window').get_attribute('data-theme'), 'dark')
                page.locator('.demo-scene-tab[data-scene="quiz"]').click()
                self.assertIn('AI 答题', page.locator('#demo-page-title').inner_text())
                self.assertGreaterEqual(page.locator('.faq-item').count(), 4)
                self.assertFalse(page.evaluate('document.documentElement.scrollWidth > document.documentElement.clientWidth'))
                page.set_viewport_size({'width': 390, 'height': 844})
                self.assertFalse(page.evaluate('document.documentElement.scrollWidth > document.documentElement.clientWidth'))
                browser.close()
        finally:
            server.shutdown()
            server.server_close()

        self.assertEqual(console_errors, [])
        self.assertEqual(page_errors, [])


class ReleaseBuildHelperTests(unittest.TestCase):
    def test_resolve_distribution_config_guards_empty_and_supports_domain(self):
        import build_release

        with tempfile.TemporaryDirectory() as tmp:
            old_root = build_release.ROOT
            build_release.ROOT = Path(tmp)
            try:
                with self.assertRaisesRegex(RuntimeError, '--domain'):
                    build_release.resolve_distribution_config()

                cfg, dl_base = build_release.resolve_distribution_config(domain='https://xiaoya.example.com/')
                self.assertEqual(cfg['portal_url'], 'https://xiaoya.example.com/')
                self.assertEqual(cfg['update_url'], 'https://xiaoya.example.com/version.json')
                self.assertEqual(cfg['license_url'], 'https://xiaoya.example.com/api/license')
                self.assertEqual(dl_base, 'https://xiaoya.example.com/downloads')

                offline_cfg, _ = build_release.resolve_distribution_config(allow_offline_only=True)
                self.assertEqual(offline_cfg['schema'], 1)
            finally:
                build_release.ROOT = old_root

    def test_extract_changelog_notes_reads_current_version_section(self):
        import build_release

        notes = build_release.extract_changelog_notes(VERSION)
        self.assertGreaterEqual(len(notes), 2)
        self.assertTrue(any('卡密' in n or '开源' in n for n in notes))


if __name__ == '__main__':
    unittest.main()
