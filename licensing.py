"""Hybrid Ed25519 licensing: online card-key activation + offline lease grace + legacy XYA1 compatibility.

The public desktop release contains only the Ed25519 public key (assets/license-public.pem).
- Legacy XYA1.* tokens: offline, per-computer Ed25519 authorization (fully preserved).
- Scheme 1 XYA2.* leases: issued by the owner's online license server upon card-key activation
  (XYAK-XXXX-XXXX-XXXX-XXXX), cached locally for offline grace, and refreshed silently online.
  Only the card key / signed lease, anonymized device hash, and app version are sent; student
  accounts, passwords, cookies, and DeepSeek API keys are never transmitted.
"""
from __future__ import annotations

import base64
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

PRODUCT = 'xiaoya-course-helper'
CARD_ALPHABET = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'
CARD_BODY_RE = re.compile(rf'^[{CARD_ALPHABET}]{{16}}$')
CLOCK_SKEW_TOLERANCE = timedelta(hours=24)
MAX_API_RESPONSE_BYTES = 65_536
TZ_CN = timezone(timedelta(hours=8))


class LicenseError(Exception):
    pass


class LeaseExpiredError(LicenseError):
    """Raised when an XYA2 offline grace lease has elapsed and needs online refresh."""


class LicenseRemoteBlockedError(LicenseError):
    """Raised when the license server explicitly blocks or revokes this device/card."""

    def __init__(self, message: str, *, code: str = 'blocked', remove_local: bool = False):
        super().__init__(message)
        self.code = code
        self.remove_local = remove_local


def asset_path(name: str) -> Path:
    return Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / 'assets' / name


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(microsecond=0).strftime('%Y-%m-%dT%H:%M:%SZ')


def _parse_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_cn_date(value: str | None) -> str:
    if not value:
        return '长期有效'
    try:
        dt = _parse_utc(value)
        if dt is None:
            return '长期有效'
        return dt.astimezone(TZ_CN).strftime('%Y-%m-%d')
    except ValueError:
        return str(value)[:10]


def _format_cn_datetime(value: str | None) -> str:
    if not value:
        return ''
    try:
        dt = _parse_utc(value)
        if dt is None:
            return ''
        return dt.astimezone(TZ_CN).strftime('%Y-%m-%d %H:%M')
    except ValueError:
        return str(value)


def machine_code() -> str:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Cryptography', 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            value = winreg.QueryValueEx(key, 'MachineGuid')[0]
        if not isinstance(value, str) or not value.strip():
            raise ValueError()
    except Exception:
        raise LicenseError('无法读取本机标识，请在Windows电脑上运行。') from None
    digest = hashlib.sha256((PRODUCT + ':' + value.strip().lower()).encode()).hexdigest()[:24].upper()
    return 'XYA-' + '-'.join(digest[i:i + 4] for i in range(0, 24, 4))


def normalize_machine(value: str) -> str:
    value = re.sub(r'[\s-]', '', value.strip().upper())
    if value.startswith('XYA'):
        value = value[3:]
    if not re.fullmatch('[0-9A-F]{24}', value):
        raise LicenseError('机器码格式不正确，请完整复制软件显示的机器码。')
    return value


def is_card_key(value: str) -> bool:
    cleaned = re.sub(r'[\s-]+', '', (value or '').strip().upper())
    if cleaned.startswith('XYAK'):
        cleaned = cleaned[4:]
        return bool(CARD_BODY_RE.fullmatch(cleaned))
    return False


def normalize_card_key(value: str) -> str:
    cleaned = re.sub(r'[\s-]+', '', (value or '').strip().upper())
    if cleaned.startswith('XYAK'):
        cleaned = cleaned[4:]
    if not CARD_BODY_RE.fullmatch(cleaned):
        raise LicenseError('卡密格式不正确，应为 XYAK-XXXX-XXXX-XXXX-XXXX。')
    return 'XYAK-' + '-'.join(cleaned[i:i + 4] for i in range(0, 16, 4))


def _validate_api_url(url: str, *, allow_localhost: bool = False) -> str:
    value = (url or '').strip().rstrip('/')
    if not value:
        return ''
    parsed = urlsplit(value)
    if parsed.username or parsed.password:
        raise LicenseError('授权服务地址不能包含认证凭据。')
    if parsed.scheme == 'https' and parsed.hostname:
        return value
    if allow_localhost and parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost'):
        return value
    raise LicenseError('授权服务仅允许使用 HTTPS 公网地址。')


def load_license_api_url(config_path: Path | None = None) -> str:
    env_url = os.environ.get('XIAOYA_LICENSE_URL', '').strip()
    if env_url:
        return _validate_api_url(env_url, allow_localhost=True)
    path = config_path or asset_path('distribution.json')
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                candidate = str(raw.get('license_url') or '').strip()
                if candidate:
                    return _validate_api_url(candidate, allow_localhost=False)
        except (OSError, ValueError, LicenseError):
            pass
    return ''


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode('ascii').rstrip('=')


def _decode(text: str) -> bytes:
    return base64.b64decode(text + '=' * (-len(text) % 4), altchars=b'-_', validate=True)


def issue_license(private_key: Ed25519PrivateKey, machine: str, name: str = '', expires: str = '') -> str:
    """Issue a legacy XYA1 offline per-machine license."""
    machine = normalize_machine(machine)
    if expires:
        try:
            expiry = date.fromisoformat(expires)
            if expiry < datetime.now(timezone.utc).date():
                raise ValueError()
        except ValueError:
            raise LicenseError('到期日期应为YYYY-MM-DD，且不能早于今天；留空为长期授权。') from None
    payload = {'schema': 1, 'product': PRODUCT, 'machine': machine, 'name': name.strip()[:80],
               'issued': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'expires': expires or None}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return 'XYA1.' + _encode(raw) + '.' + _encode(private_key.sign(raw))


def issue_lease(
    private_key: Ed25519PrivateKey,
    *,
    machine: str,
    key_id: str,
    key_masked: str,
    plan: str = '标准卡',
    note: str = '',
    max_devices: int = 2,
    bound_devices: int = 1,
    activated_at: str | None = None,
    expires_at: str | None = None,
    lease_until: str,
    server_time: str | None = None,
) -> str:
    """Issue an XYA2 online-backed short-lived offline lease signed with Ed25519."""
    now_iso = server_time or _iso_utc(_utc_now())
    payload = {
        'schema': 2,
        'product': PRODUCT,
        'mode': 'online_lease',
        'key_id': str(key_id),
        'key_masked': str(key_masked),
        'machine': normalize_machine(machine),
        'plan': str(plan or '标准卡')[:60],
        'note': str(note or '').strip()[:80],
        'max_devices': int(max_devices),
        'bound_devices': int(bound_devices),
        'activated_at': activated_at,
        'expires_at': expires_at,
        'lease_until': lease_until,
        'server_time': now_iso,
        'issued': now_iso,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return 'XYA2.' + _encode(raw) + '.' + _encode(private_key.sign(raw))


def verify_license(code: str, public_key: Ed25519PublicKey, machine: str, today: date | None = None,
                   *, allow_expired: bool = False) -> dict:
    """Verify a legacy XYA1 offline license."""
    try:
        text = ''.join(code.split())
        if len(text) > 5000:
            raise ValueError()
        prefix, payload, signature = text.split('.')
        if prefix != 'XYA1':
            raise ValueError()
        raw = _decode(payload)
        public_key.verify(_decode(signature), raw)
        record = json.loads(raw)
        if record.get('schema') != 1 or record.get('product') != PRODUCT:
            raise ValueError()
        if record.get('machine') != normalize_machine(machine):
            raise LicenseError('此授权码属于另一台电脑，请把当前机器码发给软件提供者重新授权。')
        if not isinstance(record.get('name'), str) or len(record['name']) > 80:
            raise ValueError()
        if record.get('expires') is not None:
            expiry = date.fromisoformat(record['expires'])
            if not allow_expired and (today or datetime.now(timezone.utc).date()) > expiry:
                raise LicenseError('授权已到期，请联系软件提供者续期。')
        record['mode'] = 'offline'
        return record
    except LicenseError:
        raise
    except (ValueError, TypeError, KeyError, InvalidSignature, UnicodeError):
        raise LicenseError('授权码无效或已被修改，请完整粘贴软件提供者签发的授权码。') from None


def verify_lease(
    token: str,
    public_key: Ed25519PublicKey,
    machine: str,
    *,
    now: datetime | None = None,
    high_water: datetime | None = None,
    allow_expired: bool = False,
    allow_stale_lease: bool = False,
) -> dict:
    """Verify an XYA2 Ed25519-signed online lease with clock-rollback protection."""
    try:
        text = ''.join((token or '').split())
        if len(text) > 5000:
            raise ValueError()
        prefix, payload, signature = text.split('.')
        if prefix != 'XYA2':
            raise ValueError()
        raw = _decode(payload)
        public_key.verify(_decode(signature), raw)
        record = json.loads(raw)
        if record.get('schema') != 2 or record.get('product') != PRODUCT:
            raise ValueError()
        if record.get('machine') != normalize_machine(machine):
            raise LicenseError('此授权票据属于另一台电脑，请在本机重新输入卡密激活。')
        if not isinstance(record.get('key_id'), str) or not record['key_id']:
            raise ValueError()
        lease_dt = _parse_utc(record.get('lease_until'))
        server_dt = _parse_utc(record.get('server_time') or record.get('issued'))
        expires_dt = _parse_utc(record.get('expires_at'))
        if lease_dt is None or server_dt is None:
            raise ValueError()

        if not allow_expired:
            ref_now = (now or _utc_now()).astimezone(timezone.utc)
            if ref_now < server_dt - CLOCK_SKEW_TOLERANCE:
                raise LicenseError('本机系统时间异常，请校准系统时间后联网刷新授权。')
            if high_water is not None and ref_now < high_water.astimezone(timezone.utc) - CLOCK_SKEW_TOLERANCE:
                raise LicenseError('检测到系统时钟回拨，请校准本机时间后联网刷新授权。')
            if expires_dt is not None and ref_now > expires_dt:
                raise LicenseError('授权已到期，请使用新卡密或联系软件提供者续期。')
            if not allow_stale_lease and ref_now > lease_dt:
                raise LeaseExpiredError('离线宽限期已过，请联网刷新授权状态。')

        record['mode'] = 'online_lease'
        return record
    except LicenseError:
        raise
    except (ValueError, TypeError, KeyError, InvalidSignature, UnicodeError):
        raise LicenseError('本机授权票据无效或已损坏，请重新激活。') from None


def verify_any_license(
    token: str,
    public_key: Ed25519PublicKey,
    machine: str,
    *,
    now: datetime | None = None,
    high_water: datetime | None = None,
    allow_expired: bool = False,
    allow_stale_lease: bool = False,
) -> dict:
    cleaned = ''.join((token or '').split())
    if cleaned.startswith('XYA2.'):
        return verify_lease(
            cleaned,
            public_key,
            machine,
            now=now,
            high_water=high_water,
            allow_expired=allow_expired,
            allow_stale_lease=allow_stale_lease,
        )
    return verify_license(
        cleaned,
        public_key,
        machine,
        today=(now.astimezone(timezone.utc).date() if now else None),
        allow_expired=allow_expired,
    )


def _current_app_version() -> str:
    try:
        from models import VERSION
        return str(VERSION)
    except Exception:
        return ''


class LicenseManager:
    def __init__(
        self,
        root: Path,
        public_key_path: Path | None = None,
        machine_provider=machine_code,
        *,
        data_dir: Path | None = None,
        license_api_url: str | None = None,
        http_opener=None,
    ):
        self.root = Path(root)
        self.path = (self.root / 'data' if data_dir is None else Path(data_dir)) / 'authorization.lic'
        self.state_path = self.path.parent / 'authorization.state.json'
        self.public_path = public_key_path or asset_path('license-public.pem')
        self.machine_provider = machine_provider
        self._explicit_api_url = license_api_url
        self._http_opener = http_opener
        self._runtime_block: tuple[str, str] | None = None

    def api_base_url(self) -> str:
        if self._explicit_api_url is not None:
            return _validate_api_url(self._explicit_api_url, allow_localhost=True) if self._explicit_api_url else ''
        return load_license_api_url()

    def _load_public_key(self) -> Ed25519PublicKey:
        try:
            public = serialization.load_pem_public_key(self.public_path.read_bytes())
            if not isinstance(public, Ed25519PublicKey):
                raise ValueError()
            return public
        except Exception:
            raise LicenseError('授权验证文件缺失或损坏，请重新完整解压或重装程序。') from None

    def _read_state(self) -> dict:
        try:
            raw = json.loads(self.state_path.read_text(encoding='utf-8'))
            return raw if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_state(self, data: dict) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.state_path.with_suffix('.tmp')
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(temp, self.state_path)
        except OSError:
            pass

    def _high_water(self) -> datetime | None:
        raw = self._read_state().get('high_water_utc')
        try:
            return _parse_utc(raw)
        except ValueError:
            return None

    def _bump_high_water(self, candidate: datetime | None = None, *, extra: dict | None = None) -> None:
        state = self._read_state()
        current = self._high_water()
        target = candidate or _utc_now()
        if current is None or target > current:
            state['high_water_utc'] = _iso_utc(target)
        if extra:
            state.update(extra)
        self._write_state(state)

    def _save_token(self, token: str) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix('.tmp')
            temp.write_text(''.join(token.split()), encoding='utf-8')
            os.replace(temp, self.path)
        except OSError:
            raise LicenseError('无法保存授权，请把软件完整安装或解压到可写文件夹。') from None

    def _clear_local_license(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass

    def _post_api(self, endpoint: str, payload: dict, *, timeout: float = 6.0) -> tuple[int, dict]:
        base = self.api_base_url()
        if not base:
            raise LicenseError('尚未配置在线授权服务器地址，请先部署授权后端或在下方使用旧版离线授权码。')
        url = base.rstrip('/') + endpoint
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        req = Request(
            url,
            data=body,
            headers={
                'Content-Type': 'application/json; charset=utf-8',
                'Accept': 'application/json',
                'User-Agent': f'XyaFlow/{_current_app_version() or "0"}',
            },
            method='POST',
        )
        opener = self._http_opener or urlopen
        try:
            with opener(req, timeout=timeout) as resp:
                raw = resp.read(MAX_API_RESPONSE_BYTES + 1)
                if len(raw) > MAX_API_RESPONSE_BYTES:
                    raise LicenseError('授权服务器响应体积异常。')
                parsed = json.loads(raw.decode('utf-8'))
                return int(getattr(resp, 'status', 200)), parsed if isinstance(parsed, dict) else {}
        except HTTPError as exc:
            status = int(getattr(exc, 'code', 500))
            try:
                raw = exc.read(MAX_API_RESPONSE_BYTES)
                parsed = json.loads(raw.decode('utf-8')) if raw else {}
            except Exception:
                parsed = {}
            finally:
                try:
                    exc.close()
                except Exception:
                    pass
            return status, parsed if isinstance(parsed, dict) else {}
        except (URLError, TimeoutError, OSError):
            raise ConnectionError('无法连接在线授权服务器，请检查网络连接后重试。') from None
        except (UnicodeDecodeError, ValueError):
            raise LicenseError('授权服务器响应格式异常。') from None

    def _verify(self, code: str, *, allow_expired: bool = False, allow_stale_lease: bool = False) -> dict:
        public = self._load_public_key()
        return verify_any_license(
            code,
            public,
            self.machine_provider(),
            high_water=self._high_water(),
            allow_expired=allow_expired,
            allow_stale_lease=allow_stale_lease,
        )

    def _read_code(self) -> str:
        try:
            return self.path.read_text(encoding='utf-8')
        except OSError:
            raise LicenseError('这台电脑尚未授权，请输入卡密或离线授权码激活。') from None
        except UnicodeError:
            raise LicenseError('本机授权文件已损坏，请重新激活。') from None

    def verify(self, code: str) -> dict:
        return self._verify(code)

    def current_mode(self) -> str:
        try:
            raw = ''.join(self._read_code().split())
        except LicenseError:
            return 'none'
        if raw.startswith('XYA2.'):
            return 'online_lease'
        if raw.startswith('XYA1.'):
            return 'offline'
        return 'unknown'

    def require(self) -> dict:
        if self._runtime_block is not None:
            code, message = self._runtime_block
            raise LicenseRemoteBlockedError(message, code=code)
        raw = self._read_code()
        try:
            record = self._verify(raw)
        except LeaseExpiredError:
            if self.api_base_url():
                refreshed = self.refresh(timeout=4.5)
                if refreshed.get('record'):
                    return refreshed['record']
            raise
        if record.get('mode') == 'online_lease':
            now = _utc_now()
            server_dt = _parse_utc(record.get('server_time'))
            self._bump_high_water(max(now, server_dt) if server_dt else now)
        return record

    def verify_data_source(self) -> None:
        """Check that an old workspace belongs to this machine before reusing it."""
        self._verify(self._read_code(), allow_expired=True)

    def activate(self, code: str, *, device_label: str = 'Windows 设备', app_version: str | None = None,
                 timeout: float = 8.0) -> dict:
        cleaned = (code or '').strip()
        if not cleaned:
            raise LicenseError('请输入卡密（XYAK-…）或离线授权码（XYA1.…）。')

        compact = ''.join(cleaned.split())
        if compact.startswith(('XYA1.', 'XYA2.')):
            record = self.verify(compact)
            self._save_token(compact)
            self._runtime_block = None
            if record.get('mode') == 'online_lease':
                server_dt = _parse_utc(record.get('server_time'))
                self._bump_high_water(server_dt or _utc_now(), extra={'last_refresh_at': _iso_utc(_utc_now())})
            return record

        if is_card_key(cleaned):
            normalized_key = normalize_card_key(cleaned)
            machine = self.machine_provider()
            try:
                status, data = self._post_api(
                    '/activate',
                    {
                        'card_key': normalized_key,
                        'machine': machine,
                        'app_version': app_version or _current_app_version(),
                        'device_label': (device_label or 'Windows 设备').strip()[:40],
                    },
                    timeout=timeout,
                )
            except ConnectionError as exc:
                raise LicenseError(str(exc)) from None
            if status != 200 or not data.get('ok'):
                err_code = str(data.get('code') or 'activate_failed')
                err_msg = str(data.get('error') or '在线卡密激活失败，请稍后重试。')
                raise LicenseRemoteBlockedError(err_msg, code=err_code)
            lease_token = str(data.get('lease') or '')
            record = self.verify(lease_token)
            self._save_token(lease_token)
            self._runtime_block = None
            policy = data.get('policy') if isinstance(data.get('policy'), dict) else {}
            server_dt = _parse_utc(record.get('server_time'))
            self._bump_high_water(
                server_dt or _utc_now(),
                extra={
                    'last_refresh_at': _iso_utc(_utc_now()),
                    'last_refresh_status': 'ok',
                    'allow_self_unbind': bool(policy.get('allow_self_unbind', True)),
                    'remote_announcement': str(policy.get('announcement') or ''),
                },
            )
            return record

        raise LicenseError('格式无法识别：请输入 XYAK- 开头的 20 位卡密，或 XYA1. 开头的离线授权码。')

    def refresh(self, *, timeout: float = 5.0, app_version: str | None = None) -> dict:
        raw = ''.join(self._read_code().split())
        if not raw.startswith('XYA2.'):
            record = self._verify(raw)
            return {'status': 'offline_license', 'record': record, 'message': '当前为旧版离线授权，无需联网刷新。'}

        # Verify cryptographic signature locally first (allow stale lease so expired grace can still renew)
        local_record = self._verify(raw, allow_expired=False, allow_stale_lease=True)
        if not self.api_base_url():
            verified = self._verify(raw)
            return {'status': 'offline_grace', 'record': verified, 'message': '未配置在线授权地址，当前使用本地宽限票据。'}

        try:
            status, data = self._post_api(
                '/refresh',
                {
                    'lease': raw,
                    'machine': self.machine_provider(),
                    'app_version': app_version or _current_app_version(),
                },
                timeout=timeout,
            )
        except ConnectionError:
            # Offline grace fallback: succeed if local lease_until has not elapsed
            verified = self._verify(raw)
            return {
                'status': 'offline_grace',
                'record': verified,
                'message': f"当前处于离线宽限期（有效期至 {_format_cn_date(verified.get('lease_until'))}）。",
            }

        if status == 200 and data.get('ok'):
            new_lease = str(data.get('lease') or '')
            record = self.verify(new_lease)
            self._save_token(new_lease)
            self._runtime_block = None
            policy = data.get('policy') if isinstance(data.get('policy'), dict) else {}
            server_dt = _parse_utc(record.get('server_time'))
            self._bump_high_water(
                server_dt or _utc_now(),
                extra={
                    'last_refresh_at': _iso_utc(_utc_now()),
                    'last_refresh_status': 'ok',
                    'allow_self_unbind': bool(policy.get('allow_self_unbind', True)),
                    'remote_announcement': str(policy.get('announcement') or ''),
                },
            )
            return {'status': 'refreshed', 'record': record, 'message': '在线授权状态已刷新。', 'policy': policy}

        err_code = str(data.get('code') or 'blocked')
        err_msg = str(data.get('error') or '授权校验未通过，请重新激活。')
        if err_code in ('revoked', 'device_unbound', 'invalid_lease'):
            self._clear_local_license()
            self._runtime_block = None
            raise LicenseRemoteBlockedError(err_msg, code=err_code, remove_local=True)
        if err_code in ('expired', 'maintenance', 'upgrade_required'):
            self._runtime_block = (err_code, err_msg)
            raise LicenseRemoteBlockedError(err_msg, code=err_code, remove_local=False)

        # Unknown transient server error (5xx other than maintenance): fall back to valid local lease
        if status >= 500:
            verified = self._verify(raw)
            return {
                'status': 'offline_grace',
                'record': verified,
                'message': f"授权服务暂时繁忙，已自动使用本地离线宽限（至 {_format_cn_date(verified.get('lease_until'))}）。",
            }
        raise LicenseRemoteBlockedError(err_msg, code=err_code)

    def unbind(self, *, timeout: float = 6.0) -> dict:
        raw = ''.join(self._read_code().split())
        if not raw.startswith('XYA2.'):
            raise LicenseError('当前为旧版一机一码离线授权，不支持云端解绑；如需切换卡密可直接输入新卡密覆盖。')
        # Verify signature & machine binding locally
        self._verify(raw, allow_expired=True)
        try:
            status, data = self._post_api(
                '/unbind',
                {
                    'lease': raw,
                    'machine': self.machine_provider(),
                },
                timeout=timeout,
            )
        except ConnectionError as exc:
            raise LicenseError(f'{exc} 为避免浪费设备名额，解绑必须在联网状态下完成。') from None

        if status == 200 and data.get('ok'):
            self._clear_local_license()
            self._runtime_block = None
            return {
                'ok': True,
                'message': str(data.get('message') or '本机已解绑，设备名额已释放。'),
                'remaining_unbinds': data.get('remaining_unbinds'),
            }
        err_code = str(data.get('code') or 'unbind_failed')
        err_msg = str(data.get('error') or '解绑失败，请稍后重试。')
        raise LicenseRemoteBlockedError(err_msg, code=err_code)

    def describe(self) -> dict:
        try:
            machine = self.machine_provider()
        except LicenseError as exc:
            machine = str(exc)
        online_url = ''
        try:
            online_url = self.api_base_url()
        except LicenseError:
            online_url = ''
        state = self._read_state()
        base = {
            'authorized': False,
            'mode': 'none',
            'online_configured': bool(online_url),
            'has_local_lease': self.current_mode() == 'online_lease',
            'machine_code': machine,
            'key_masked': '',
            'plan': '',
            'name': '',
            'expires': '',
            'expires_at': '',
            'lease_until': '',
            'bound_devices': 0,
            'max_devices': 0,
            'can_unbind': False,
            'issued': '',
            'last_refresh_at': _format_cn_datetime(state.get('last_refresh_at')),
            'blocked_code': self._runtime_block[0] if self._runtime_block else '',
            'message': '',
            'data_dir': str(self.path.parent),
        }
        try:
            record = self.require()
        except LicenseError as exc:
            base['message'] = str(exc)
            if isinstance(exc, LicenseRemoteBlockedError):
                base['blocked_code'] = exc.code
            return base

        mode = record.get('mode', 'offline')
        if mode == 'online_lease':
            exp_iso = record.get('expires_at')
            return {
                **base,
                'authorized': True,
                'mode': 'online_lease',
                'key_masked': record.get('key_masked') or '',
                'plan': record.get('plan') or '在线卡密',
                'name': record.get('note') or '',
                'expires': _format_cn_date(exp_iso) if exp_iso else '长期有效',
                'expires_at': exp_iso or '',
                'lease_until': _format_cn_datetime(record.get('lease_until')),
                'bound_devices': int(record.get('bound_devices') or 1),
                'max_devices': int(record.get('max_devices') or 1),
                'can_unbind': bool(online_url and state.get('allow_self_unbind', True)),
                'issued': _format_cn_datetime(record.get('issued')),
                'message': '本机已激活（在线卡密 · 支持离线宽限）',
            }
        return {
            **base,
            'authorized': True,
            'mode': 'offline',
            'plan': '旧版离线授权',
            'name': record.get('name') or '',
            'expires': record.get('expires') or '长期有效',
            'issued': record.get('issued') or '',
            'message': '本机已授权（旧版离线模式）',
        }


def ensure_owner_keys(private_path: Path, public_path: Path):
    """Build-time only. Never silently rotate a key and invalidate issued licenses."""
    if private_path.exists():
        private = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
        if not isinstance(private, Ed25519PrivateKey):
            raise LicenseError('签发私钥格式不正确。')
    else:
        if public_path.exists():
            raise LicenseError('公钥已存在但签发私钥丢失，已停止自动更换；请恢复原私钥备份。')
        private = Ed25519PrivateKey.generate()
        private_path.parent.mkdir(parents=True, exist_ok=True)
        with private_path.open('xb') as f:
            f.write(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    public_bytes = private.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    if public_path.exists() and public_path.read_bytes() != public_bytes:
        raise LicenseError('签发私钥与发布公钥不匹配，已停止构建。')
    public_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.write_bytes(public_bytes)
    return private
