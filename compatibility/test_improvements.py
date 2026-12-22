import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright
from compatibility import test_support as s
from compatibility.prepare_source import prepare
from compatibility.xiaoya_improvements import install

AUTH = 'https://infra.ai-augmented.com/app/auth/oauth2/login?' + urlencode({
    'client_id': 'xy_client_example', 'school': '10000',
    'redirect_uri': 'https://example.ai-augmented.com/api/jw-starcmooc/user/authorCallback?school=10000'})
ENTRY = s.models.ENTRY_URL
RESOURCE = ENTRY + '/12/resource/_/34'
CREDENTIALS = s.credentials.Credentials('offline-user', 'offline-password', True)


def login_html(hidden_duplicate=False, variant=False, challenge=False, redirect=False):
    username = '输入你的账号' if variant else '请输入手机号/账号'
    tab = '账号密码登录' if variant else '手机号/账号登录'
    duplicate = '<div style="display:none"><input placeholder="请输入手机号/账号"><input type="password" placeholder="请输入密码"></div>' if hidden_duplicate else ''
    captcha = '<input placeholder="验证码" id="captcha">' if challenge else ''
    action = ('location.href=' + repr(ENTRY)) if redirect else 'window.submitted+=1'
    return f'''<!doctype html><meta charset="utf-8"><button role="tab" aria-selected="true">{tab}</button>
    {duplicate}<input id="username" autocomplete="username" placeholder="{username}">
    <input id="password" type="password" placeholder="请输入密码">{captcha}
    <button onclick="{action}">登 录</button><script>window.submitted=0</script>'''


class LoginBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel='msedge', headless=True)
    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
    def setUp(self):
        self.context = self.browser.new_context()
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.messages = []
    def route(self, html):
        def respond(route):
            url = route.request.url
            if url.startswith('https://infra.ai-augmented.com/'):
                body = html
            elif url.startswith(RESOURCE):
                body = '<div class="group-resource-header"><div class="header-file" title="视频.mp4">视频.mp4</div></div>'
            elif url.startswith(ENTRY):
                body = '<div class="user_info"><div class="name">离线用户 测试学校</div></div><button title="点击查看/刷新待完成学习任务">待办</button>'
            else:
                route.abort()
                return
            route.fulfill(status=200, content_type='text/html; charset=utf-8', body=body)
        self.context.route('**/*', respond)
        self.page.goto(AUTH)
    def site(self, creds=CREDENTIALS):
        return s.browser_adapter.SiteAdapter(self.context, self.page, threading.Event(), self.messages.append, lambda: creds)

    def test_supported_school_oauth_is_still_required(self):
        self.assertTrue(s.login.trusted_login_url(AUTH))
        self.assertFalse(s.login.trusted_login_url(AUTH.replace('school=10000', 'school=99999')))
        self.assertFalse(s.login.trusted_login_url(AUTH.replace('infra.ai-augmented.com', 'example.org')))

    def test_old_hidden_duplicate_failure_is_fixed(self):
        self.route(login_html(hidden_duplicate=True))
        self.assertEqual(s.ORIGINAL_LOGIN_ATTEMPT(s.login.LoginForm(self.page), CREDENTIALS), 'not_ready')
        self.assertEqual(s.login.LoginForm(self.page).attempt(CREDENTIALS), 'submitted')
        self.assertEqual(self.page.locator('#username').input_value(), CREDENTIALS.username)
        self.assertEqual(self.page.evaluate('window.submitted'), 1)

    def test_variant_placeholders_and_spaced_login_button(self):
        self.route(login_html(variant=True))
        self.assertEqual(s.login.LoginForm(self.page).attempt(CREDENTIALS), 'submitted')
        self.assertEqual(self.page.evaluate('window.submitted'), 1)

    def test_challenge_is_left_for_user_after_filling(self):
        self.route(login_html(challenge=True))
        self.assertEqual(s.login.LoginForm(self.page).attempt(CREDENTIALS), 'challenge')
        self.assertEqual(self.page.evaluate('window.submitted'), 0)
        self.assertEqual(self.page.locator('#password').input_value(), CREDENTIALS.password)

    def test_redirect_restores_original_resource(self):
        self.route(login_html(variant=True, redirect=True))
        self.site().wait_login(RESOURCE, seconds=5)
        self.assertEqual(self.page.url, RESOURCE)
        self.assertTrue(any('登录已就绪' in text for text in self.messages))

    def test_missing_credentials_are_explained_without_submitting(self):
        self.route(login_html())
        with self.assertRaises(s.browser_adapter.NeedsAttention):
            self.site(s.credentials.Credentials('', '', False)).wait_login(ENTRY, seconds=.7)
        self.assertTrue(any('尚未保存' in text for text in self.messages))
        self.assertEqual(self.page.evaluate('window.submitted'), 0)

    def test_bad_password_message_stops_without_repeated_submission(self):
        html = login_html() + '<div role="alert" class="ant-message-error" style="display:none" id="error">账号或密码错误</div>'
        html = html.replace('window.submitted+=1', "window.submitted+=1;document.getElementById('error').style.display='block'")
        self.route(html)
        with self.assertRaises(s.browser_adapter.LoginBlocked): self.site().wait_login(ENTRY, seconds=3)
        self.assertEqual(self.page.evaluate('window.submitted'), 1)

    def test_same_form_is_not_repeatedly_submitted_while_waiting(self):
        self.route(login_html())
        with self.assertRaises(s.browser_adapter.NeedsAttention): self.site().wait_login(ENTRY, seconds=.8)
        self.assertEqual(self.page.evaluate('window.submitted'), 1)

    def test_wait_pumps_browser_events_and_stop_is_effective(self):
        self.route(login_html())
        site = self.site()
        self.page.evaluate('setTimeout(()=>window.testEvent=42,100)')
        site.wait(.2)
        self.assertEqual(self.page.evaluate('window.testEvent'), 42)
        site.stop.set()
        with self.assertRaises(s.browser_adapter.Stopped): site.wait(.1)


class WorkflowTests(unittest.TestCase):
    def worker(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        return s.worker.Worker(Path(temporary.name))
    def task(self, n=1):
        return s.models.Task(title=f'视频{n}.mp4', course='合成课程', kind='自主观看', url=RESOURCE.replace('/34', '/' + str(n)))

    def test_one_click_logs_in_reads_and_preserves_queue_order(self):
        worker = self.worker()
        first, second = self.task(1), self.task(2)
        first.removed = True
        worker.queue.tasks = [second, first]
        site = types.SimpleNamespace(navigate=Mock(), page=types.SimpleNamespace(bring_to_front=Mock()),
                                     read_tasks=Mock(return_value=[first, second]), account_key=Mock(return_value='test-account'))
        worker.ensure_browser = Mock(return_value=site)
        worker.handle('login_read', None)
        self.assertEqual([task.uid for task in worker.queue.tasks], [second.uid, first.uid])
        self.assertTrue(worker.queue.tasks[1].removed)
        self.assertEqual(worker.queue.account_key, 'test-account')
        self.assertFalse(any(task.done for task in worker.queue.tasks))

    def test_wrong_account_does_not_merge_tasks(self):
        worker = self.worker()
        worker.queue.account_key = 'expected'
        site = types.SimpleNamespace(navigate=Mock(), page=types.SimpleNamespace(bring_to_front=Mock()),
                                     read_tasks=Mock(), account_key=Mock(return_value='other'))
        worker.ensure_browser = Mock(return_value=site)
        with self.assertRaises(s.browser_adapter.NeedsAttention): worker.handle('login_read', None)
        site.read_tasks.assert_not_called()

    def test_closed_task_tab_creates_own_page_not_other_open_tab(self):
        worker = self.worker()
        context = Mock()
        new_page = Mock()
        context.new_page.return_value = new_page
        worker.context = context
        old_page = Mock(context=context)
        old_page.is_closed.return_value = True
        worker.adapter = types.SimpleNamespace(page=old_page)
        context.pages = [object()]
        site = worker.ensure_browser()
        self.assertIs(site.page, new_page)
        self.assertIs(site.context, context)

    def test_enter_task_failure_retries_same_task_before_playback(self):
        worker = self.worker()
        task = self.task()
        site = types.SimpleNamespace(open_task=Mock(side_effect=[s.browser_adapter.NeedsAttention('暂时未加载'), s.browser_adapter.Stopped()]),
                                     navigate=Mock(), account_key=Mock(return_value='same-account'), wait=Mock())
        worker.adapter = site
        worker.ensure_browser = Mock(return_value=site)
        with self.assertRaises(s.browser_adapter.Stopped): worker.study(task, 1, False, False)
        self.assertEqual(site.open_task.call_count, 2)
        self.assertEqual(worker.queue.current_id, task.uid)
        self.assertFalse(task.done)

    def test_login_block_does_not_restart_task(self):
        worker = self.worker()
        task = self.task()
        site = types.SimpleNamespace(open_task=Mock(side_effect=s.browser_adapter.LoginBlocked('账号错误')))
        worker.adapter = site
        with self.assertRaises(s.browser_adapter.LoginBlocked): worker.study(task, 1, False, False)
        site.open_task.assert_called_once()

    def test_done_still_requires_platform_evidence(self):
        task = self.task()
        with self.assertRaises(ValueError): s.models.TaskQueue([task]).mark_done(task, '')
        one = s.models.Observation(title=task.title, course=task.course, completed=True, complete_evidence='平台完成图标')
        self.assertFalse(s.models.completion_confirmed(task, [one]))
        self.assertTrue(s.models.completion_confirmed(task, [one, one]))

    def test_two_video_tasks_play_confirm_verify_then_continue(self):
        worker = self.worker()
        tasks = [self.task(1), self.task(2)]
        worker.queue.tasks = tasks
        clock = [100.0]
        actions = []
        class Site:
            current_task = None
            confirmed = False
            running = False
            page = types.SimpleNamespace(url=ENTRY)
            def navigate(self, url): self.page.url = url; actions.append(('navigate', url))
            def account_key(self): return 'synthetic-account'
            def checkpoint(self): worker.stop_event.is_set() and (_ for _ in ()).throw(s.browser_adapter.Stopped())
            def open_task(self, task):
                self.current_task, self.confirmed, self.running = task, False, False
                self.page.url = task.url
                actions.append(('open', task.uid))
            def observe(self):
                return s.models.Observation(title=self.current_task.title, course=self.current_task.course,
                    progress=100 if self.running else 0, has_video=True, current=1 if self.running else 0,
                    duration=1, paused=not self.running, ended=self.running, rate=1,
                    completed=self.confirmed, complete_evidence='平台完成图标：xy_btn_task_finish' if self.confirmed else '')
            def wait_video(self, task): return self.observe()
            def play(self): self.running = True; actions.append(('play', self.current_task.uid))
            def pause(self): actions.append(('pause', self.current_task.uid))
            def set_speed(self, rate, experimental): return rate
            def wait(self, seconds): clock[0] += seconds
            def is_login(self): return False
            def confirm_completion(self):
                self.confirmed = True
                actions.append(('confirm', self.current_task.uid))
                return True
            def verify_finished(self, task, samples):
                evidence = s.models.completion_confirmed(task, samples)
                if not evidence: raise s.browser_adapter.NeedsAttention('缺少完成证据')
                actions.append(('verified', task.uid))
                return evidence + '；合成测试复核通过'
        site = Site()
        worker.adapter = site
        worker.ensure_browser = lambda: site
        with patch.object(s.worker.time, 'monotonic', side_effect=lambda: clock[0]):
            worker.handle('run', ([task.uid for task in tasks], 1.0, False, False))
        self.assertTrue(all(task.done for task in tasks))
        self.assertEqual([uid for action, uid in actions if action == 'open'], [task.uid for task in tasks])
        self.assertLess(actions.index(('verified', tasks[0].uid)), actions.index(('open', tasks[1].uid)))
        self.assertEqual(worker.queue.current_id, '')

    def test_source_bridge_is_reviewable_and_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ['worker.py', 'browser_adapter.py', 'models.py', 'login.py', 'credentials.py']:
                (root / name).write_text('# synthetic source\n', encoding='utf-8')
            app = root / 'app.py'
            app.write_text('def main(): pass\n\nif __name__ == "__main__":\n    main()\n', encoding='utf-8')
            prepare(root)
            first = app.read_text(encoding='utf-8')
            prepare(root)
            self.assertEqual(first, app.read_text(encoding='utf-8'))
            self.assertIn('_install_xiaoya(globals())', first)


class GuiFlowTests(unittest.TestCase):
    def app(self, credentials):
        App = s.app_namespace['App']
        app = object.__new__(App)
        app.busy = app.closing = False
        app.status, app.worker = Mock(), types.SimpleNamespace(credentials=Mock(), commands=Mock())
        app.worker.credentials.load.return_value = credentials
        app.login_settings = Mock()
        app.set_busy = Mock()
        return app

    def test_missing_settings_open_dialog_before_worker_becomes_busy(self):
        app = self.app(s.credentials.Credentials('', '', False))
        app.send('login_read')
        app.login_settings.assert_called_once()
        app.worker.commands.put.assert_not_called()
        self.assertFalse(app.busy)

    def test_saved_settings_dispatch_one_login_and_read_command(self):
        app = self.app(CREDENTIALS)
        app.send('login_read')
        app.worker.commands.put.assert_called_once_with(('login_read', None))
        self.assertTrue(app._fix_select_pending)

    def test_selection_waits_for_read_queue_completion_log(self):
        app = self.app(CREDENTIALS)
        app._fix_select_pending = True
        app.log_text = Mock()
        app.log_text.index.return_value = '2.0'
        app.select_pending = Mock()
        app.append_log('正在读取')
        app.select_pending.assert_not_called()
        app.append_log('12:00:00  队列已就绪：核对后开始')
        app.select_pending.assert_called_once()


if __name__ == '__main__':
    unittest.main(verbosity=2)
