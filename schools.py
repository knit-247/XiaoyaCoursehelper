"""Open multi-school Xiaoya platform registry with strict HTTPS/OAuth allowlist validation."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sys

SCHOOL_ID_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{1,31}$')
HOST_RE = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$')
OAUTH_VAL_RE = re.compile(r'^[A-Za-z0-9._-]{1,80}$')


class SchoolConfigError(ValueError):
    pass


@dataclass(frozen=True)
class SchoolProfile:
    id: str
    name: str
    short_name: str
    learning_host: str
    auth_host: str
    entry_path: str
    login_path: str
    callback_path: str
    oauth_client_id: str
    oauth_school_id: str
    verified: bool = False
    contributor: str = ''

    @property
    def entry_url(self) -> str:
        return f'https://{self.learning_host}{self.entry_path}'

    def to_public_dict(self) -> dict:
        return {
            'id': self.id,
            'name': self.name,
            'short_name': self.short_name,
            'learning_host': self.learning_host,
            'auth_host': self.auth_host,
            'entry_url': self.entry_url,
            'verified': self.verified,
            'contributor': self.contributor,
        }


DEFAULT_SCHOOL = SchoolProfile(
    id='example',
    name='示例高校（请配置学校站点）',
    short_name='未配置学校',
    learning_host='example.ai-augmented.com',
    auth_host='infra.ai-augmented.com',
    entry_path='/app/jx-web/mycourse',
    login_path='/app/auth/oauth2/login',
    callback_path='/api/jw-starcmooc/user/authorCallback',
    oauth_client_id='xy_client_example',
    oauth_school_id='10000',
    verified=False,
    contributor='内置模板',
)

_ACTIVE_SCHOOL: SchoolProfile = DEFAULT_SCHOOL


def schools_asset_dir() -> Path:
    return Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / 'assets' / 'schools'


def _clean_path(raw: object, default: str) -> str:
    value = str(raw or default).strip()
    if not value.startswith('/') or any(c in value for c in (' ', '\r', '\n', '?', '#')):
        raise SchoolConfigError(f'无效的平台路径：{value}')
    return value.rstrip('/') or '/'


def parse_school_profile(raw: dict) -> SchoolProfile:
    if not isinstance(raw, dict):
        raise SchoolConfigError('学校配置必须是 JSON 对象。')
    if raw.get('schema', 1) != 1:
        raise SchoolConfigError('不支持的学校配置 schema 版本。')
    school_id = str(raw.get('id') or '').strip().lower()
    if not SCHOOL_ID_RE.fullmatch(school_id):
        raise SchoolConfigError(f'学校 ID 格式无效：{school_id}')
    name = str(raw.get('name') or '').strip()[:60]
    if not name:
        raise SchoolConfigError(f'学校 {school_id} 缺少名称。')
    short_name = str(raw.get('short_name') or name).strip()[:24]
    learning_host = str(raw.get('learning_host') or '').strip().lower()
    auth_host = str(raw.get('auth_host') or '').strip().lower()
    if not HOST_RE.fullmatch(learning_host) or not HOST_RE.fullmatch(auth_host):
        raise SchoolConfigError(f'学校 {school_id} 的域名格式无效。')
    client_id = str(raw.get('oauth_client_id') or '').strip()
    oauth_school = str(raw.get('oauth_school_id') or '').strip()
    if not OAUTH_VAL_RE.fullmatch(client_id) or not OAUTH_VAL_RE.fullmatch(oauth_school):
        raise SchoolConfigError(f'学校 {school_id} 的 OAuth 参数无效。')
    return SchoolProfile(
        id=school_id,
        name=name,
        short_name=short_name,
        learning_host=learning_host,
        auth_host=auth_host,
        entry_path=_clean_path(raw.get('entry_path'), '/app/jx-web/mycourse'),
        login_path=_clean_path(raw.get('login_path'), '/app/auth/oauth2/login'),
        callback_path=_clean_path(raw.get('callback_path'), '/api/jw-starcmooc/user/authorCallback'),
        oauth_client_id=client_id,
        oauth_school_id=oauth_school,
        verified=bool(raw.get('verified', False)),
        contributor=str(raw.get('contributor') or '').strip()[:40],
    )


def _iter_school_dirs(
    schools_dir: Path | None = None,
    extra_dirs: list[Path] | tuple[Path, ...] | None = None,
) -> list[Path]:
    dirs: list[Path] = [Path(schools_dir) if schools_dir is not None else schools_asset_dir()]
    for extra in (extra_dirs or ()):
        p = Path(extra)
        if p not in dirs:
            dirs.append(p)
    return dirs


def list_schools(
    schools_dir: Path | None = None,
    *,
    extra_dirs: list[Path] | tuple[Path, ...] | None = None,
) -> list[SchoolProfile]:
    found: dict[str, SchoolProfile] = {}
    for directory in _iter_school_dirs(schools_dir, extra_dirs):
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob('*.json')):
            try:
                raw = json.loads(path.read_text(encoding='utf-8'))
                profile = parse_school_profile(raw)
                found[profile.id] = profile
            except (OSError, ValueError, SchoolConfigError):
                continue
    real_ids = sorted(
        (sid for sid in found if sid != DEFAULT_SCHOOL.id),
        key=lambda sid: (not found[sid].verified, sid),
    )
    if real_ids:
        return [found[sid] for sid in real_ids]
    return [found.get(DEFAULT_SCHOOL.id, DEFAULT_SCHOOL)]


def default_school(
    schools_dir: Path | None = None,
    *,
    extra_dirs: list[Path] | tuple[Path, ...] | None = None,
) -> SchoolProfile:
    schools = list_schools(schools_dir, extra_dirs=extra_dirs)
    return schools[0] if schools else DEFAULT_SCHOOL


def get_school(
    school_id: str,
    *,
    schools_dir: Path | None = None,
    extra_dirs: list[Path] | tuple[Path, ...] | None = None,
) -> SchoolProfile:
    target = (school_id or '').strip().lower()
    for profile in list_schools(schools_dir, extra_dirs=extra_dirs):
        if profile.id == target:
            return profile
    if target == DEFAULT_SCHOOL.id:
        return DEFAULT_SCHOOL
    raise SchoolConfigError(f'未找到学校配置：{school_id}')


def get_active_school() -> SchoolProfile:
    return _ACTIVE_SCHOOL


def set_active_school(
    school: str | SchoolProfile,
    *,
    schools_dir: Path | None = None,
    extra_dirs: list[Path] | tuple[Path, ...] | None = None,
) -> SchoolProfile:
    global _ACTIVE_SCHOOL
    profile = school if isinstance(school, SchoolProfile) else get_school(
        school, schools_dir=schools_dir, extra_dirs=extra_dirs,
    )
    _ACTIVE_SCHOOL = profile
    # Keep legacy module-level constants in models.py synchronized for runtime patches & callers
    models_mod = sys.modules.get('models')
    if models_mod is not None:
        models_mod.ENTRY_URL = profile.entry_url
        models_mod.LEARNING_HOST = profile.learning_host
        models_mod.AUTH_HOST = profile.auth_host
    return profile


class SchoolConfigStore:
    """Persists the user's selected school ID in <data_dir>/school.json (no secrets)."""

    def __init__(self, path: Path, *, extra_dirs: list[Path] | tuple[Path, ...] | None = None):
        self.path = Path(path)
        self.extra_dirs = tuple(extra_dirs) if extra_dirs is not None else (self.path.parent / 'schools',)

    def load_id(self, *, schools_dir: Path | None = None) -> str:
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(raw, dict) and isinstance(raw.get('school_id'), str):
                saved = raw['school_id'].strip().lower()
                if saved:
                    return saved
        except (OSError, ValueError):
            pass
        return default_school(schools_dir, extra_dirs=self.extra_dirs).id

    def load_profile(self, *, schools_dir: Path | None = None) -> SchoolProfile:
        sid = self.load_id(schools_dir=schools_dir)
        try:
            return get_school(sid, schools_dir=schools_dir, extra_dirs=self.extra_dirs)
        except SchoolConfigError:
            return default_school(schools_dir, extra_dirs=self.extra_dirs)

    def save_id(self, school_id: str, *, schools_dir: Path | None = None) -> SchoolProfile:
        profile = get_school(school_id, schools_dir=schools_dir, extra_dirs=self.extra_dirs)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps({'schema': 1, 'school_id': profile.id}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        os.replace(temp, self.path)
        return profile
