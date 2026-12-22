"""Build the public Windows onedir release, ZIP, optional Inno Setup installer, and version manifest."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

from licensing import ensure_owner_keys
from models import VERSION

ROOT = Path(__file__).resolve().parent
NAME = 'XiaoyaCourseHelper'
TZ_CN = timezone(timedelta(hours=8))
DEFAULT_MIN_SUPPORTED_VERSION = '0.8.0'


def run(args):
    subprocess.run([sys.executable, '-m', 'PyInstaller', *args], cwd=ROOT, check=True)


def find_iscc() -> Path | None:
    found = shutil.which('iscc') or shutil.which('ISCC')
    if found:
        return Path(found)
    candidates = [
        Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')) / 'Inno Setup 6' / 'ISCC.exe',
        Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Inno Setup 6' / 'ISCC.exe',
        Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs' / 'Inno Setup 6' / 'ISCC.exe',
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def normalize_domain(domain: str) -> str:
    value = (domain or '').strip()
    if not value:
        return ''
    value = re.sub(r'^https?://', '', value, flags=re.I).strip().rstrip('/')
    if not value or '/' in value or '@' in value or ' ' in value:
        raise ValueError('域名格式不正确，例如：xiaoya.example.com')
    return value


def extract_changelog_notes(version: str = VERSION, changelog_path: Path | None = None) -> list[str]:
    path = changelog_path or (ROOT / 'CHANGELOG.md')
    if not path.is_file():
        return []
    lines = path.read_text(encoding='utf-8').splitlines()
    header_re = re.compile(rf'^#\s+v?{re.escape(version)}(?:[\s（(]|$)')
    collecting = False
    notes: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if stripped.startswith('# '):
            if collecting:
                break
            if header_re.match(stripped):
                collecting = True
            continue
        if collecting and stripped.startswith('- '):
            item = stripped[2:].strip()
            if item:
                notes.append(item)
    return notes[:10]


def resolve_distribution_config(
    *,
    domain: str = '',
    access_mode: str = '',
    portal_url: str = '',
    download_base: str = '',
    update_url: str = '',
    license_url: str = '',
    telemetry_url: str = '',
    feedback_url: str = '',
    repo_url: str = '',
    community_url: str = '',
    allow_offline_only: bool = False,
) -> tuple[dict, str]:
    dist_path = ROOT / 'assets' / 'distribution.json'
    existing = {
        'schema': 1,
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
    if dist_path.is_file():
        try:
            loaded = json.loads(dist_path.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                for key in ('access_mode', 'update_url', 'portal_url', 'license_url',
                            'telemetry_url', 'feedback_url', 'github_url', 'community_url', 'channel'):
                    if isinstance(loaded.get(key), str):
                        existing[key] = loaded[key].strip()
        except (OSError, ValueError):
            pass

    if access_mode.strip():
        existing['access_mode'] = access_mode.strip().lower()
    if existing['access_mode'] not in ('open', 'license'):
        existing['access_mode'] = 'open'

    clean_domain = normalize_domain(domain)
    if clean_domain:
        base = f'https://{clean_domain}'
        existing['portal_url'] = portal_url.strip() or f'{base}/'
        existing['update_url'] = update_url.strip() or f'{base}/version.json'
        existing['license_url'] = license_url.strip() or f'{base}/api/license'
        existing['telemetry_url'] = telemetry_url.strip() or f'{base}/api/telemetry/heartbeat'
        existing['feedback_url'] = feedback_url.strip() or f'{base}/api/feedback'
        effective_download_base = download_base.strip() or f'{base}/downloads'
    else:
        if portal_url.strip():
            existing['portal_url'] = portal_url.strip()
        if update_url.strip():
            existing['update_url'] = update_url.strip()
        if license_url.strip():
            existing['license_url'] = license_url.strip()
        if telemetry_url.strip():
            existing['telemetry_url'] = telemetry_url.strip()
        if feedback_url.strip():
            existing['feedback_url'] = feedback_url.strip()
        effective_download_base = download_base.strip()
        if not effective_download_base and existing['portal_url'].startswith('https://'):
            effective_download_base = existing['portal_url'].rstrip('/') + '/downloads'

    clean_repo = repo_url.strip()
    if clean_repo:
        existing['github_url'] = clean_repo
        if not community_url.strip() and not existing['community_url']:
            existing['community_url'] = clean_repo.rstrip('/') + '/discussions'
    if community_url.strip():
        existing['community_url'] = community_url.strip()

    if not allow_offline_only and (not existing['update_url'] or not existing['license_url']):
        raise RuntimeError(
            '尚未配置公网域名（distribution.json 中的 update_url / license_url 为空）。\n'
            '请传入 --domain 你的域名 进行正式公网打包；若仅需构建纯离线版，请显式传入 --allow-offline-only。'
        )
    return existing, effective_download_base


def write_version_manifest(out_parent: Path, installer_path: Path | None, installer_sha: str,
                           portal_url: str = '', download_base: str = '',
                           min_supported_version: str = DEFAULT_MIN_SUPPORTED_VERSION,
                           repo_url: str = '', icp_number: str = '') -> Path:
    size_mb = round(installer_path.stat().st_size / (1024 * 1024), 1) if installer_path and installer_path.is_file() else 0.0
    installer_name = installer_path.name if installer_path else f'{NAME}-Setup-v{VERSION}.exe'
    base = download_base.rstrip('/')
    download_url = f'{base}/{installer_name}' if base else ''
    notes = extract_changelog_notes(VERSION) or [
        '默认开源免激活直入工作台，内置透明可一键关闭的匿名统计与脱敏反馈',
        '新增多高校配置体系，支持 3 分钟 JSON PR 适配更多小雅高校',
        '全新 WebView2 高清现代桌面界面与标准 Windows 安装程序（Inno Setup）',
    ]
    manifest = {
        'schema': 1,
        'latest_version': VERSION,
        'released_at': datetime.now(TZ_CN).strftime('%Y-%m-%d'),
        'installer_name': installer_name,
        'download_url': download_url,
        'portal_url': portal_url.strip(),
        'sha256': installer_sha,
        'size_mb': size_mb,
        'min_supported_version': min_supported_version,
        'repo_url': repo_url.strip(),
        'icp_number': icp_number.strip(),
        'announcement': '',
        'changelog': notes,
    }
    target = out_parent / f'version-v{VERSION}.json'
    target.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return target


def write_release(out: Path, private_bytes: bytes | None):
    files = [p for p in out.rglob('*') if p.is_file()]
    local_files = {'xiaoyalicensemanager.exe', 'xiaoyalicensesigner.exe', 'signing-key.dpapi', 'local-data.dpapi',
                   'authorization.lic', 'login.dat', 'deepseek.dat', 'licenses.db', 'session.secret'}
    for p in files:
        relative = p.relative_to(out)
        if (relative.parts[0] == 'server'
                or any(part in {'data', 'owner', 'output', '.venv', '.git', '.playwright-cli'} for part in relative.parts)
                or 'private-key' in p.name.lower() or p.name.lower() in local_files):
            raise RuntimeError('发布目录含不能分发的本机数据或签发工具：' + str(relative))
        if private_bytes and private_bytes in p.read_bytes():
            raise RuntimeError('发布目录包含签发私钥，停止打包。')
    inventory = {p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    (out / 'SHA256.json').write_text(json.dumps(inventory, indent=2, ensure_ascii=False), encoding='utf-8')
    archive = out.parent / (out.name + '.zip')
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=5) as z:
        for p in out.rglob('*'):
            if p.is_file():
                z.write(p, p.relative_to(out.parent))
    prefix = out.name + '/'
    with zipfile.ZipFile(archive) as z:
        actual = {n[len(prefix):] for n in z.namelist() if n.startswith(prefix)}
        if actual != set(inventory) | {'SHA256.json'}:
            raise RuntimeError('发布清单不一致。')
        for name, digest in inventory.items():
            if hashlib.sha256(z.read(prefix + name)).hexdigest() != digest:
                raise RuntimeError('发布文件哈希不匹配：' + name)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix('.zip.sha256').write_text(digest + '  ' + archive.name + '\n', encoding='ascii')
    print('PUBLIC_ZIP', archive, flush=True)
    print('SHA256', digest, flush=True)
    print('VERIFIED_FILES', len(inventory), flush=True)


def build_installer(out: Path, *, portal_url: str = '', download_base: str = '',
                    repo_url: str = '', icp_number: str = '') -> None:
    iss = ROOT / 'installer' / 'XiaoyaCourseHelper.iss'
    if not iss.is_file():
        print('INSTALLER_SCRIPT_MISSING', iss, flush=True)
        return
    iscc = find_iscc()
    if iscc is None:
        manifest = write_version_manifest(
            out.parent, None, '', portal_url=portal_url, download_base=download_base,
            repo_url=repo_url, icp_number=icp_number,
        )
        print('INNO_SETUP_NOT_FOUND', '安装 Inno Setup 6 后可运行:',
              f'ISCC.exe /DMyAppVersion={VERSION} /DSourceDir="{out}" /DOutputDir="{out.parent}" "{iss}"',
              flush=True)
        print('VERSION_MANIFEST_DRAFT', manifest, flush=True)
        return
    subprocess.run([
        str(iscc),
        f'/DMyAppVersion={VERSION}',
        f'/DSourceDir={out}',
        f'/DOutputDir={out.parent}',
        str(iss),
    ], cwd=ROOT, check=True)
    installer_exe = out.parent / f'{NAME}-Setup-v{VERSION}.exe'
    if not installer_exe.is_file():
        raise RuntimeError('Inno Setup 编译完成但未找到安装包：' + str(installer_exe))
    digest = hashlib.sha256(installer_exe.read_bytes()).hexdigest()
    installer_exe.with_suffix('.exe.sha256').write_text(digest + '  ' + installer_exe.name + '\n', encoding='ascii')
    manifest = write_version_manifest(
        out.parent, installer_exe, digest, portal_url=portal_url, download_base=download_base,
        repo_url=repo_url, icp_number=icp_number,
    )
    print('INSTALLER_EXE', installer_exe, flush=True)
    print('INSTALLER_SHA256', digest, flush=True)
    print('VERSION_MANIFEST', manifest, flush=True)


def main():
    parser = argparse.ArgumentParser(description='构建 XyaFlow 学习工作台 Windows 客户端安装包与公网版本清单')
    parser.add_argument('--client-only', action='store_true', help='沿用现有本机签发工具，只构建客户端')
    parser.add_argument('--domain', default='', help='公网域名（如 xiaoya.example.com），自动填充全部 HTTPS 地址')
    parser.add_argument('--access-mode', choices=('open', 'license'), default='open', help='默认准入模式：open（开源免激活）或 license（卡密准入）')
    parser.add_argument('--portal-url', default='', help='公网下载官网地址（覆盖 --domain 默认值）')
    parser.add_argument('--download-base', default='', help='公网安装包基础目录 URL（覆盖 --domain 默认值）')
    parser.add_argument('--update-url', default='', help='更新清单 HTTPS 地址（覆盖 --domain 默认值）')
    parser.add_argument('--license-url', default='', help='在线授权 API 基础地址（覆盖 --domain 默认值）')
    parser.add_argument('--telemetry-url', default='', help='匿名使用统计 HTTPS 接口（覆盖 --domain 默认值）')
    parser.add_argument('--feedback-url', default='', help='用户脱敏反馈 HTTPS 接口（覆盖 --domain 默认值）')
    parser.add_argument('--repo-url', default='', help='可选：GitHub 公开仓库 URL（写入 version.json 与 distribution.json）')
    parser.add_argument('--community-url', default='', help='可选：社区交流 URL（默认派生为 <repo-url>/discussions）')
    parser.add_argument('--icp-number', default='', help='可选：ICP 备案号（写入 version.json 供官网页脚显示）')
    parser.add_argument('--school-file', action='append', default=[], help='可选：打包期注入的高校白名单 JSON 文件路径（可多次传入，不污染公开源码）')
    parser.add_argument('--write-distribution', action='store_true', help='同时将解析后的公网地址写回 assets/distribution.json')
    parser.add_argument('--allow-offline-only', action='store_true', help='允许在未配置公网域名时构建纯离线安装包')
    args = parser.parse_args()

    out = ROOT / 'release' / f'{NAME}-v{VERSION}-win-x64'
    if out.exists():
        raise RuntimeError('同名发布目录已存在，请保留旧包并更新版本号。')

    dist_config, download_base = resolve_distribution_config(
        domain=args.domain,
        access_mode=args.access_mode,
        portal_url=args.portal_url,
        download_base=args.download_base,
        update_url=args.update_url,
        license_url=args.license_url,
        telemetry_url=args.telemetry_url,
        feedback_url=args.feedback_url,
        repo_url=args.repo_url,
        community_url=args.community_url,
        allow_offline_only=args.allow_offline_only,
    )
    if args.write_distribution:
        (ROOT / 'assets' / 'distribution.json').write_text(
            json.dumps(dist_config, indent=2, ensure_ascii=False) + '\n',
            encoding='utf-8',
        )

    owner = ROOT / 'owner' / '授权管理工具'
    pub_key_path = ROOT / 'assets' / 'license-public.pem'
    priv_key_path = owner / 'private-key.pem'
    private_bytes: bytes | None = None
    if priv_key_path.is_file() or not pub_key_path.is_file():
        ensure_owner_keys(priv_key_path, pub_key_path)
        private_bytes = priv_key_path.read_bytes()

    with tempfile.TemporaryDirectory(prefix='xiaoya-assets-') as tmp_dir:
        staged_assets = Path(tmp_dir) / 'assets'
        shutil.copytree(ROOT / 'assets', staged_assets)
        (staged_assets / 'distribution.json').write_text(
            json.dumps(dist_config, indent=2, ensure_ascii=False) + '\n',
            encoding='utf-8',
        )
        # Never bundle distribution.example.json into the public installer
        (staged_assets / 'distribution.example.json').unlink(missing_ok=True)
        if args.school_file:
            staged_schools = staged_assets / 'schools'
            staged_schools.mkdir(parents=True, exist_ok=True)
            injected_real = False
            for raw_path in args.school_file:
                src_school = Path(raw_path).resolve()
                if not src_school.is_file():
                    raise RuntimeError(f'未找到学校配置文件：{src_school}')
                shutil.copy2(src_school, staged_schools / src_school.name)
                if src_school.stem.lower() != 'example':
                    injected_real = True
            if injected_real:
                (staged_schools / 'example.json').unlink(missing_ok=True)

        shared = ['--noconfirm', '--clean', '--onedir', '--windowed', '--icon', str(ROOT / 'assets/app.ico'),
                  '--add-data', str(staged_assets) + ';assets']
        run([*shared, '--name', NAME, '--collect-all', 'playwright', '--collect-all', 'webview',
             '--collect-all', 'pythonnet', '--collect-all', 'clr_loader', 'app.py'])
        exe = ROOT / 'dist' / NAME / f'{NAME}.exe'
        for i in range(1, 5):
            subprocess.run([str(exe), '--self-check', '--instance', str(i)], check=True, timeout=30)
        shutil.copytree(exe.parent, out, ignore=shutil.ignore_patterns('data'))
        for i in (1,):
            (out / f'账号{i}.cmd').write_text(f'@echo off\ncd /d "%~dp0"\nstart "" "{NAME}.exe" --instance {i}\n', encoding='ascii')
        (out / '启动小雅助手.cmd').write_text(f'@echo off\ncd /d "%~dp0"\nstart "" "{NAME}.exe"\n', encoding='ascii')
        for source, target in [('README.md', '使用说明.md'), ('CHANGELOG.md', '更新说明.md'), ('requirements-lock.txt', '依赖版本.txt')]:
            if (ROOT / source).is_file():
                shutil.copy2(ROOT / source, out / target)
        if (ROOT / 'LICENSE').is_file():
            shutil.copy2(ROOT / 'LICENSE', out / 'LICENSE')
        (out / 'docs').mkdir(exist_ok=True)
        for name in ('DeepSeek答题与单账号稳定说明.md',):
            src_doc = ROOT / 'docs' / name
            if src_doc.is_file():
                shutil.copy2(src_doc, out / 'docs' / name)
        write_release(out, private_bytes)
        build_installer(
            out,
            portal_url=dist_config.get('portal_url', ''),
            download_base=download_base,
            repo_url=args.repo_url,
            icp_number=args.icp_number,
        )
        if args.client_only or not (ROOT / 'license_manager.py').is_file():
            print('EXISTING_OWNER_TOOL_AND_KEYS_PRESERVED', flush=True)
            return
        run([*shared, '--name', 'XiaoyaLicenseManager', '--distpath', str(ROOT / 'build/owner-dist'),
             '--workpath', str(ROOT / 'build/owner-work'), '--specpath', str(ROOT / 'build/owner-spec'), 'license_manager.py'])
        shutil.copytree(ROOT / 'build/owner-dist/XiaoyaLicenseManager', owner, dirs_exist_ok=True)
        if (ROOT / 'docs/授权管理说明.md').is_file():
            shutil.copy2(ROOT / 'docs/授权管理说明.md', owner / '使用说明.md')
        print('OWNER_TOOL_LOCAL_ONLY', owner / 'XiaoyaLicenseManager.exe', flush=True)
        print('PRIVATE_KEY_NOT_IN_PUBLIC_ZIP', flush=True)


if __name__ == '__main__':
    main()
