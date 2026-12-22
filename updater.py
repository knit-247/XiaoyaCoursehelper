"""Lightweight, privacy-preserving release update checker.

Only fetches a static version.json manifest over HTTPS (or localhost when
explicitly overridden via XIAOYA_UPDATE_URL for local testing). Never sends
machine codes, credentials, cookies, or usage telemetry.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from licensing import asset_path

MAX_MANIFEST_BYTES = 65_536
TZ_CN = timezone(timedelta(hours=8))


def parse_version(text: str) -> tuple[int, ...]:
    cleaned = (text or '').strip().lstrip('vV')
    if not cleaned:
        return (0,)
    parts = re.findall(r'\d+', cleaned.split('-', 1)[0])
    if not parts:
        return (0,)
    return tuple(int(part) for part in parts[:4])


def is_newer_version(latest: str, current: str) -> bool:
    left = parse_version(latest)
    right = parse_version(current)
    width = max(len(left), len(right))
    return left + (0,) * (width - len(left)) > right + (0,) * (width - len(right))


def validate_url(url: str, *, allow_localhost: bool = False) -> str:
    value = (url or '').strip()
    if not value:
        return ''
    parsed = urlsplit(value)
    if parsed.username or parsed.password:
        raise ValueError('更新地址不能包含认证凭据。')
    if parsed.scheme == 'https' and parsed.hostname:
        return value
    if allow_localhost and parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost'):
        return value
    raise ValueError('仅允许使用 HTTPS 公网地址。')


def load_distribution_config(config_path: Path | None = None) -> dict:
    path = config_path or asset_path('distribution.json')
    data = {
        'access_mode': 'open',
        'update_url': '',
        'portal_url': '',
        'license_url': '',
        'telemetry_url': '',
        'feedback_url': '',
        'github_url': '',
        'community_url': '',
        'channel': 'stable',
    }
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                for key in ('access_mode', 'update_url', 'portal_url', 'license_url',
                            'telemetry_url', 'feedback_url', 'github_url', 'community_url', 'channel'):
                    if isinstance(raw.get(key), str):
                        data[key] = raw[key].strip()
        except (OSError, ValueError):
            pass

    server_base = os.environ.get('XIAOYA_SERVER_URL', '').strip().rstrip('/')
    if server_base:
        data['update_url'] = data['update_url'] or f'{server_base}/version.json'
        data['license_url'] = data['license_url'] or f'{server_base}/api/license'
        data['telemetry_url'] = data['telemetry_url'] or f'{server_base}/api/telemetry/heartbeat'
        data['feedback_url'] = data['feedback_url'] or f'{server_base}/api/feedback'
        data['_from_env'] = True
        data['_license_from_env'] = True
        data['_telemetry_from_env'] = True

    env_map = [
        ('XIAOYA_ACCESS_MODE', 'access_mode', None),
        ('XIAOYA_UPDATE_URL', 'update_url', '_from_env'),
        ('XIAOYA_PORTAL_URL', 'portal_url', None),
        ('XIAOYA_LICENSE_URL', 'license_url', '_license_from_env'),
        ('XIAOYA_TELEMETRY_URL', 'telemetry_url', '_telemetry_from_env'),
        ('XIAOYA_FEEDBACK_URL', 'feedback_url', '_telemetry_from_env'),
        ('XIAOYA_GITHUB_URL', 'github_url', None),
        ('XIAOYA_COMMUNITY_URL', 'community_url', None),
    ]
    for env_key, field, flag in env_map:
        val = os.environ.get(env_key, '').strip()
        if val:
            data[field] = val
            if flag:
                data[flag] = True

    mode = (data.get('access_mode') or 'open').strip().lower()
    data['access_mode'] = mode if mode in ('open', 'license') else 'open'
    return data


def _now_iso() -> str:
    return datetime.now(TZ_CN).isoformat(timespec='seconds')


def _safe_optional_url(value: object, *, allow_localhost: bool) -> str:
    if not isinstance(value, str) or not value.strip():
        return ''
    try:
        return validate_url(value, allow_localhost=allow_localhost)
    except ValueError:
        return ''


def check_for_updates(current_version: str, *, config_path: Path | None = None,
                      timeout: float = 5.0, opener=None) -> dict:
    config = load_distribution_config(config_path)
    allow_localhost = bool(config.get('_from_env'))
    portal_url = _safe_optional_url(config.get('portal_url', ''), allow_localhost=allow_localhost)
    base = {
        'status': 'unconfigured',
        'current_version': current_version,
        'latest_version': current_version,
        'released_at': '',
        'installer_name': '',
        'download_url': '',
        'portal_url': portal_url,
        'sha256': '',
        'size_mb': 0,
        'min_supported_version': '',
        'announcement': '',
        'changelog': [],
        'update_url': '',
        'checked_at': _now_iso(),
        'message': '尚未配置公网更新地址，可在部署官网后于 distribution.json 中填写。',
    }
    raw_url = config.get('update_url', '').strip()
    if not raw_url:
        return base
    try:
        update_url = validate_url(raw_url, allow_localhost=allow_localhost)
    except ValueError as exc:
        return {**base, 'status': 'error', 'message': str(exc)}

    base['update_url'] = update_url
    fetch = opener or urlopen
    request = Request(
        update_url,
        headers={
            'Accept': 'application/json',
            'User-Agent': f'XyaFlow/{current_version}',
        },
        method='GET',
    )
    try:
        with fetch(request, timeout=timeout) as response:
            raw = response.read(MAX_MANIFEST_BYTES + 1)
            if len(raw) > MAX_MANIFEST_BYTES:
                return {**base, 'status': 'error', 'message': '更新清单体积超出限制，已忽略。'}
        manifest = json.loads(raw.decode('utf-8'))
        if not isinstance(manifest, dict) or manifest.get('schema') != 1:
            return {**base, 'status': 'error', 'message': '更新清单格式不受支持。'}
    except (HTTPError, URLError, TimeoutError, OSError):
        return {**base, 'status': 'error', 'message': '暂时无法连接更新服务，不影响本地离线使用。'}
    except (UnicodeDecodeError, ValueError):
        return {**base, 'status': 'error', 'message': '更新清单解析失败。'}

    latest = str(manifest.get('latest_version') or '').strip()
    if not latest:
        return {**base, 'status': 'error', 'message': '更新清单缺少版本号。'}

    download_url = _safe_optional_url(manifest.get('download_url'), allow_localhost=allow_localhost)
    manifest_portal = _safe_optional_url(manifest.get('portal_url'), allow_localhost=allow_localhost) or portal_url
    changelog = [str(item).strip() for item in manifest.get('changelog', [])
                 if isinstance(item, str) and item.strip()][:12]
    sha256 = str(manifest.get('sha256') or '').strip().lower()
    if sha256 and not re.fullmatch(r'[0-9a-f]{64}', sha256):
        sha256 = ''
    try:
        size_mb = round(float(manifest.get('size_mb') or 0), 1)
    except (TypeError, ValueError):
        size_mb = 0.0

    announcement = str(manifest.get('announcement') or '').strip()[:300]
    newer = is_newer_version(latest, current_version)
    return {
        **base,
        'status': 'update_available' if newer else 'up_to_date',
        'latest_version': latest,
        'released_at': str(manifest.get('released_at') or '').strip()[:32],
        'installer_name': str(manifest.get('installer_name') or '').strip()[:120],
        'download_url': download_url,
        'portal_url': manifest_portal,
        'sha256': sha256,
        'size_mb': max(0.0, size_mb),
        'min_supported_version': str(manifest.get('min_supported_version') or '').strip()[:32],
        'announcement': announcement,
        'changelog': changelog,
        'message': (f'发现新版本 v{latest}，建议前往官网下载安装包覆盖升级（自动保留资料）。'
                    if newer else f'当前已是最新版本 v{current_version}。'),
    }
