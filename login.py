"""Normal password form login on the verified school's OAuth login page only."""
from urllib.parse import parse_qs, urlsplit
import re
import time

from playwright.sync_api import TimeoutError as PlaywrightTimeout

from credentials import Credentials
from schools import get_active_school


def trusted_login_url(url: str) -> bool:
    try:
        school = get_active_school()
        p = urlsplit(url)
        query = parse_qs(p.query)
        redirect = urlsplit(query.get('redirect_uri', [''])[0])
        return (p.scheme == 'https' and p.hostname == school.auth_host and not p.username and not p.password
                and p.port in (None, 443) and p.path == school.login_path
                and query.get('client_id') == [school.oauth_client_id]
                and (query.get('school') or parse_qs(redirect.query).get('school')) == [school.oauth_school_id]
                and redirect.scheme == 'https' and redirect.hostname == school.learning_host
                and not redirect.username and not redirect.password and redirect.port in (None, 443)
                and redirect.path == school.callback_path)
    except (TypeError, ValueError):
        return False


class LoginForm:
    CHALLENGE_GRACE_SECONDS = 2.0
    CHALLENGE_SELECTOR = (
        'input[placeholder*="验证码"], input[aria-label*="验证码"], '
        'input[autocomplete="one-time-code"], .geetest_panel, .yidun_popup, .nc-container, '
        '[class*="captcha" i], [id*="captcha" i]'
    )
    MESSAGE_SELECTOR = '.ant-message-error, .ant-form-item-explain-error, [role="alert"]'
    CHALLENGE_ERROR = re.compile(
        r'验证码.{0,20}(错误|不正确|不匹配|失效|过期|有误|无效)|(?:请输入|请填写).{0,8}验证码'
    )
    ACCOUNT_ERROR = re.compile(r'(账号|账户|密码).*(错误|不正确|不存在|不匹配)|尝试.*频繁|被锁定')

    def __init__(self, page):
        self.page = page

    def challenge_visible(self):
        candidates = self.page.locator(self.CHALLENGE_SELECTOR)
        return any(candidates.nth(i).is_visible() for i in range(candidates.count()))

    def issues(self):
        messages = self.page.locator(self.MESSAGE_SELECTOR)
        account_error = challenge_error = generic_failure = False
        for i in range(messages.count()):
            message = messages.nth(i)
            if not message.is_visible():
                continue
            try:
                text = message.inner_text(timeout=500)
            except PlaywrightTimeout:
                continue
            if self.CHALLENGE_ERROR.search(text):
                challenge_error = True
            elif self.ACCOUNT_ERROR.search(text):
                account_error = True
            elif '登录失败' in text:
                generic_failure = True
        return account_error or (generic_failure and not challenge_error), challenge_error

    def failed(self):
        return self.issues()[0]

    def attempt(self, credentials: Credentials) -> str:
        if not credentials.enabled or not trusted_login_url(self.page.url):
            return 'untrusted'
        try:
            notice = self.page.get_by_role('dialog').filter(has_text='当前页面显示区域较小')
            if notice.count() == 1 and notice.is_visible():
                notice.get_by_role('button', name='知道了', exact=True).click(timeout=3000)
            username = self.page.get_by_placeholder('请输入手机号/账号', exact=True)
            password = self.page.get_by_placeholder('请输入密码', exact=True)
            if username.count() != 1 or not username.is_visible():
                tab = self.page.get_by_role('tab', name='手机号/账号登录', exact=True)
                if tab.count() == 1 and tab.is_visible() and tab.get_attribute('aria-selected') != 'true':
                    tab.click(timeout=3000)
            if username.count() != 1 or password.count() != 1 or not username.is_visible() or not password.is_visible():
                return 'not_ready'
            if not trusted_login_url(self.page.url):
                return 'untrusted'
            username.fill(credentials.username, timeout=5000)
            if not trusted_login_url(self.page.url):
                return 'untrusted'
            password.fill(credentials.password, timeout=5000)

            deadline = time.monotonic() + self.CHALLENGE_GRACE_SECONDS
            while time.monotonic() < deadline:
                if not trusted_login_url(self.page.url):
                    return 'manual'
                if self.challenge_visible():
                    return 'challenge'
                self.page.wait_for_timeout(100)
            self._try_remember()
            if not trusted_login_url(self.page.url):
                return 'manual'
            if self.challenge_visible():
                return 'challenge'
            submit = self.page.get_by_role('button', name='登录', exact=True)
            if submit.count() != 1 or not submit.is_visible() or not submit.is_enabled():
                return 'manual'
            submit.click(timeout=2500)
        except Exception:
            # A timed out click can already have been delivered. Do not try again
            # or let Playwright's exception print the password fill arguments.
            return 'manual'
        return 'submitted'

    def _try_remember(self):
        try:
            remember = self.page.get_by_role('checkbox', name=re.compile('一周内免密登录'))
            if remember.count() == 1 and remember.is_visible() and remember.is_enabled():
                remember.check(timeout=800)
        except Exception:
            # The site can disable this optional preference independently of sign-in.
            pass
