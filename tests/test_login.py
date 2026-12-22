from pathlib import Path
import tempfile
import threading
import unittest

from playwright.sync_api import sync_playwright

from browser_adapter import NeedsAttention, SiteAdapter
from credentials import Credentials
from fixtures.login import AUTH_URL, FakeLogin
from fixtures.site import COURSE, DEADLINE, TITLES, FakeSite
from login import LoginForm, trusted_login_url
from models import ENTRY_URL, Task


class LoginURLTests(unittest.TestCase):
    def test_only_verified_school_and_callback_receive_credentials(self):
        self.assertTrue(trusted_login_url(AUTH_URL))
        for url in [AUTH_URL.replace('https:', 'http:', 1), AUTH_URL.replace('infra.', 'fake.'),
                    AUTH_URL.replace('school=10000', 'school=99999'),
                    AUTH_URL.replace('xy_client_example', 'other-client'),
                    AUTH_URL.replace('https%3A%2F%2Fexample.', 'https%3A%2F%2Ffake.'),
                    AUTH_URL.replace('infra.ai', 'user@infra.ai', 1)]:
            self.assertFalse(trusted_login_url(url), url)


class LoginBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()

    @classmethod
    def tearDownClass(cls):
        cls.pw.stop()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.context = self.pw.chromium.launch_persistent_context(
            self.temp.name, channel='msedge', headless=False, chromium_sandbox=True)
        FakeSite().install(self.context)
        self.fake = FakeLogin()
        self.fake.install(self.context)
        self.page = self.context.new_page()
        self.logs = []
        self.stop = threading.Event()
        self.credentials = Credentials('fixture-account', 'fixture-password')
        self.site = SiteAdapter(self.context, self.page, self.stop, self.logs.append, lambda: self.credentials)

    def tearDown(self):
        self.context.close()
        self.temp.cleanup()

    def test_auto_login_checks_account_then_returns_to_exact_checkpoint(self):
        self.page.goto(ENTRY_URL)
        self.site.expected_account = self.site.account_key()
        task = Task(TITLES[0], COURSE, DEADLINE, '自主观看', ENTRY_URL + '/123/resource/456/1')
        self.page.goto(AUTH_URL)
        self.site.wait_login(task.url, seconds=12)
        self.assertEqual(self.fake.submits, 1)
        self.assertTrue(self.fake.remembered)
        self.assertTrue(self.site.wait_video(task).matches(task))
        self.assertEqual(self.page.url, task.url)
        self.assertNotIn(self.credentials.password, '\n'.join(self.logs))

    def test_bad_password_is_submitted_once_and_does_not_leak_to_log(self):
        self.credentials.password = 'fixture-intentionally-wrong'
        self.page.goto(AUTH_URL)
        with self.assertRaisesRegex(NeedsAttention, '停止自动重试'):
            self.site.wait_login(seconds=8)
        self.assertEqual(self.fake.submits, 1)
        self.assertNotIn(self.credentials.password, '\n'.join(self.logs))

    def test_captcha_fills_credentials_but_waits_for_person_to_submit(self):
        self.fake.challenge = True
        self.page.goto(AUTH_URL)
        self.assertEqual(LoginForm(self.page).attempt(self.credentials), 'challenge')
        self.assertEqual(self.page.get_by_placeholder('请输入手机号/账号').input_value(), self.credentials.username)
        self.assertEqual(self.page.get_by_placeholder('请输入密码', exact=True).input_value(), self.credentials.password)
        self.assertEqual(self.fake.submits, 0)
        self.assertEqual(self.page.get_by_placeholder('请输入验证码').input_value(), '')

    def test_delayed_captcha_does_not_trigger_an_automatic_submit(self):
        self.fake.challenge_delay_ms = 700
        self.page.goto(AUTH_URL)
        self.assertEqual(LoginForm(self.page).attempt(self.credentials), 'challenge')
        self.assertEqual(self.fake.submits, 0)
        self.assertEqual(self.page.get_by_placeholder('请输入验证码').input_value(), '')

    def test_disabled_remember_checkbox_does_not_block_sign_in(self):
        self.fake.remember_disabled = True
        self.page.goto(AUTH_URL)
        self.site.wait_login(seconds=12)
        self.assertEqual(self.page.url, ENTRY_URL)
        self.assertEqual(self.fake.submits, 1)
        self.assertFalse(self.fake.remembered)

    def test_expired_captcha_waits_for_manual_retry_then_resumes(self):
        self.fake.challenge = True
        self.page.goto(AUTH_URL)
        field = self.page.get_by_placeholder('请输入验证码')
        submit = self.page.get_by_role('button', name='登录', exact=True)

        def simulate_person(message):
            self.logs.append(message)
            if '完成字母验证码' in message:
                self.assertEqual(self.fake.submits, 0)
                self.assertEqual(field.input_value(), '')
                field.fill('fixture-expired')
                submit.click()
            elif '验证码错误或已过期' in message:
                self.assertEqual(self.fake.submits, 1)
                field.fill('fixture-answer')
                submit.click()

        self.site.emit = simulate_person
        self.site.wait_login(seconds=12)
        self.assertEqual(self.fake.submits, 2)
        self.assertEqual(self.page.url, ENTRY_URL)
        self.assertEqual(sum('验证码错误或已过期' in message for message in self.logs), 1)

    def test_disabled_auto_login_does_not_fill_or_submit(self):
        self.credentials.enabled = False
        self.page.goto(AUTH_URL)
        with self.assertRaises(NeedsAttention):
            self.site.wait_login(seconds=1)
        self.assertEqual(self.page.get_by_placeholder('请输入密码', exact=True).input_value(), '')
        self.assertEqual(self.fake.submits, 0)

    def test_other_client_form_never_receives_credentials(self):
        self.page.goto(AUTH_URL.replace('xy_client_example', 'other-client'))
        self.assertEqual(LoginForm(self.page).attempt(self.credentials), 'untrusted')
        self.assertEqual(self.page.get_by_placeholder('请输入密码', exact=True).input_value(), '')
        self.assertEqual(self.fake.submits, 0)


if __name__ == '__main__':
    unittest.main()
