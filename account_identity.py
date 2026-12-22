"""Observe normal identity responses; never persist tokens or raw user IDs."""
import hashlib
import unicodedata
from urllib.parse import urlsplit

from schools import get_active_school


def name_keys(value):
    raw = ' '.join(value.split())
    canonical = ''.join(c for c in unicodedata.normalize('NFKC', raw)
                        if not c.isspace() and unicodedata.category(c) != 'Cf')
    if canonical in ('', '加载中', '正在加载', '用户', '未登录', 'undefined', 'null', '--', '...'):
        return '', set()
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    return digest, {digest, hashlib.sha256(raw.encode()).hexdigest()}


class IdentityObserver:
    def __init__(self, context):
        self.key = ''
        context.on('response', self.response)
        context.on('request', self.request)

    def request(self, request):
        try:
            school = get_active_school()
            p = urlsplit(request.url)
            if (request.resource_type == 'document' and
                    (p.hostname == school.auth_host and p.path == school.login_path
                     or p.hostname == school.learning_host and p.path.rstrip('/') == school.entry_path)):
                self.key = ''
        except Exception:
            pass

    def response(self, response):
        try:
            p = urlsplit(response.url)
            if (p.scheme != 'https' or not p.hostname or
                    not (p.hostname == 'ai-augmented.com' or p.hostname.endswith('.ai-augmented.com'))
                    or not p.path.endswith('/oauth2/info') or response.request.method != 'GET'):
                return
            if response.status in (401, 403):
                self.key = ''
                return
            if not response.ok:
                return
            data = response.json()
            if data.get('success') is not True:
                return
            user_id = data['data']['info']['id']
            if isinstance(user_id, bool) or not isinstance(user_id, (str, int)):
                return
            value = str(user_id).strip()
            if not value or len(value) > 160:
                return
            self.key = 'uid:' + hashlib.sha256((get_active_school().learning_host + '\0' + value).encode()).hexdigest()
        except Exception:
            # Observing identity must not expose arbitrary response data/errors.
            pass


def observer(context):
    current = getattr(context, '_xiaoya_account_identity', None)
    if current is None:
        current = IdentityObserver(context)
        context._xiaoya_account_identity = current
    return current
