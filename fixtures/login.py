"""Synthetic password login; never sends credentials to the real service."""
import json
from urllib.parse import urlencode, urlsplit

from models import ENTRY_URL

AUTH_URL = 'https://infra.ai-augmented.com/app/auth/oauth2/login?' + urlencode({
    'response_type': 'code', 'state': 'fixture', 'client_id': 'xy_client_example',
    'redirect_uri': 'https://example.ai-augmented.com/api/jw-starcmooc/user/authorCallback?cb=' + ENTRY_URL,
    'school': '10000', 'lang': 'zh_CN'})


class FakeLogin:
    def __init__(self, challenge=False):
        self.challenge = challenge
        self.challenge_delay_ms = 0
        self.remember_disabled = False
        self.submits = 0
        self.remembered = False

    def install(self, context):
        context.route('https://infra.ai-augmented.com/**', self.route)

    def route(self, route):
        if urlsplit(route.request.url).path == '/fixture-auth-submit':
            self.submits += 1
            body = route.request.post_data_json
            self.remembered = body.get('remember', False)
            if (self.challenge or self.challenge_delay_ms) and body.get('challenge') != 'fixture-answer':
                route.fulfill(json={'ok': False, 'error': '登录失败：验证码已过期'})
                return
            ok = body.get('username') == 'fixture-account' and body.get('password') == 'fixture-password'
            route.fulfill(json={'ok': ok, 'error': '' if ok else '账号或密码不正确'})
            return
        challenge = '<input name="challenge" placeholder="请输入验证码">' if self.challenge else ''
        remember_disabled = ' disabled' if self.remember_disabled else ''
        route.fulfill(content_type='text/html; charset=utf-8', body=f'''<!doctype html><html lang="zh-CN"><body>
        <div role="tab" aria-selected="true">手机号/账号登录</div>
        <div title="示例高校">示例高校</div>
        <form id="login"><input name="username" placeholder="请输入手机号/账号"><input name="password" type="password" placeholder="请输入密码">
        <span id="challenge-slot">{challenge}</span>
        <label><input type="checkbox" id="remember"{remember_disabled}>一周内免密登录 ｜</label><button>登录</button></form>
        <div class="ant-message-error" style="display:none"></div>
        <div role="dialog">当前页面显示区域较小<button onclick="this.parentElement.remove()">知道了</button></div>
        <script>
          const form = document.querySelector('form');
          const error = document.querySelector('.ant-message-error');
          const delay = {self.challenge_delay_ms};
          if (delay) {{
            form.elements.password.addEventListener('input', () => setTimeout(() => {{
              const field = document.createElement('input');
              field.name = 'challenge';
              field.placeholder = '请输入验证码';
              document.getElementById('challenge-slot').append(field);
            }}, delay), {{once: true}});
          }}
          form.onsubmit = async event => {{
            event.preventDefault();
            error.style.display = 'none';
            const response = await fetch('/fixture-auth-submit', {{method: 'POST', body: JSON.stringify({{
              username: form.elements.username.value,
              password: form.elements.password.value,
              challenge: form.elements.challenge?.value,
              remember: document.getElementById('remember').checked
            }})}});
            const result = await response.json();
            if (result.ok) location.href = {json.dumps(ENTRY_URL)};
            else {{error.textContent = result.error; error.style.display = 'block';}}
          }};
        </script></body></html>''')
