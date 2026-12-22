"""Small native Android build using Google's tools; no Gradle or external app libraries."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import zipfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / 'android'
SDK = ROOT / 'output/android-sdk'
VERSION = '0.6.0'
# Native Android tools on Windows do not reliably accept Unicode file paths.
# Each build gets a fresh ASCII staging tree; no stale classes can enter an APK.
BUILD = Path(tempfile.mkdtemp(prefix='xiaoya-android-'))


def java_home():
    for value in (os.environ.get('XIAOYA_JAVA_HOME'), os.environ.get('JAVA_HOME')):
        if value and (Path(value) / 'bin/javac.exe').is_file(): return Path(value)
    for folder in Path(os.environ.get('ProgramFiles', 'C:/Program Files')).glob('JetBrains/*/jbr'):
        if (folder / 'bin/javac.exe').is_file(): return folder
    raise RuntimeError('请设置XIAOYA_JAVA_HOME为JDK17或更新版本的目录')


def run(args, env=None):
    subprocess.run([str(a) for a in args], cwd=ROOT, env=env, check=True)


def test(jdk):
    destination = BUILD / 'test-classes'
    destination.mkdir(parents=True, exist_ok=True)
    names = ['Target', 'FormPolicy', 'Account', 'FillDiagnostics']
    sources = [APP / f'src/cn/keli/xiaoya/accounts/{n}.java' for n in names]
    sources += [APP / f'enhanced/cn/keli/xiaoya/accounts/{n}.java' for n in ('SwitchFacts', 'SwitchEngine')]
    sources += list((APP / 'test').rglob('*.java'))
    run([jdk / 'bin/javac.exe', '--release', '8', '-encoding', 'UTF-8', '-d', destination, *sources])
    run([jdk / 'bin/java.exe', '-cp', destination, 'cn.keli.xiaoya.accounts.FormPolicyTest'])
    run([jdk / 'bin/java.exe', '-cp', destination, 'cn.keli.xiaoya.accounts.SwitchEngineTest'])


def signing(jdk):
    owner = ROOT / 'owner/android-signing'
    owner.mkdir(parents=True, exist_ok=True)
    key = owner / 'xiaoya-accounts-test.p12'
    password_file = owner / 'signing-password.txt'
    certificate_record = APP / 'signing-certificate.sha256'
    if not key.exists() and certificate_record.exists():
        raise RuntimeError('APK签名密钥不在本机，请恢复原密钥，不能静默更换导致升级失败')
    env = os.environ.copy()
    if not key.exists():
        password_file.write_text(secrets.token_urlsafe(32), encoding='ascii')
    if not password_file.exists(): raise RuntimeError('请恢复APK签名密钥的密码文件')
    env['XIAOYA_ANDROID_SIGNING_PASSWORD'] = password_file.read_text(encoding='ascii').strip()
    if not key.exists():
        run([jdk / 'bin/keytool.exe', '-genkeypair', '-keystore', key, '-storetype', 'PKCS12', '-alias', 'xiaoya',
             '-keyalg', 'RSA', '-keysize', '3072', '-validity', '10000', '-dname', 'CN=Xiaoya Accounts Personal Test',
             '-storepass:env', 'XIAOYA_ANDROID_SIGNING_PASSWORD', '-keypass:env', 'XIAOYA_ANDROID_SIGNING_PASSWORD'], env)
    certificate = BUILD / 'signing-certificate.der'
    run([jdk / 'bin/keytool.exe', '-exportcert', '-keystore', key, '-alias', 'xiaoya', '-file', certificate,
         '-storepass:env', 'XIAOYA_ANDROID_SIGNING_PASSWORD'], env)
    digest = hashlib.sha256(certificate.read_bytes()).hexdigest()
    if certificate_record.exists() and certificate_record.read_text().strip() != digest:
        raise RuntimeError('本机APK签名密钥与已记录的公钥指纹不一致')
    certificate_record.write_text(digest + '\n', encoding='ascii')
    return key, env


def verify_package(tools, apk, release, enhanced):
    def dump(*args):
        return subprocess.check_output([str(tools / 'aapt2.exe'), 'dump', *[str(x) for x in args]], cwd=BUILD).decode('utf-8')
    badging = dump('badging', apk)
    manifest = dump('xmltree', apk, '--file', 'AndroidManifest.xml')
    service = dump('xmltree', apk, '--file', 'res/xml/autofill_service.xml')
    assert "name='cn.keli.xiaoya.accounts'" in badging and f"versionName='{VERSION}'" in badging
    assert "versionCode='600'" in badging and "minSdkVersion:'28'" in badging and "targetSdkVersion:'35'" in badging
    assert 'android.permission.BIND_AUTOFILL_SERVICE' in manifest
    assert 'android.service.autofill.AutofillService' in manifest
    assert ('android.permission.BIND_ACCESSIBILITY_SERVICE' in manifest) == enhanced
    assert ('accessibilityservice.AccessibilityService' in manifest) == enhanced
    assert 'E: uses-permission' not in manifest
    assert '.FillConsentActivity' in manifest and '.FillTestActivity' in manifest
    assert 'cn.keli.xiaoya.accounts.MainActivity' in service
    assert 'supportsInlineSuggestions' in service and '=true' in service
    candidate = dump('xmltree', apk, '--file', 'res/layout/autofill_candidate.xml')
    assert candidate.count('E: TextView') == 2 and 'minHeight' in candidate
    with zipfile.ZipFile(apk) as z:
        names = z.namelist()
        assert z.testzip() is None
        assert not any(n.lower().endswith(('.java', '.class', '.pem', '.p12', '.json', '.txt')) for n in names)
        assert ('res/xml/automation_service.xml' in names) == enhanced
        dex = z.read('classes.dex')
        assert dex.startswith(b'dex\n') and b'AccountAutofillService' in dex
        assert b'FormPolicyTest' not in dex and b'SwitchEngineTest' not in dex
        assert (b'Lcn/keli/xiaoya/accounts/AutomationService;' in dex) == enhanced
        assert (b'Lcn/keli/xiaoya/accounts/SwitchEngine;' in dex) == enhanced
    automation = dump('xmltree', apk, '--file', 'res/xml/automation_service.xml') if enhanced else ''
    if enhanced:
        assert 'com.ccnu.jx.xiaoya' in automation
        assert any('canTakeScreenshot' in line and '=false' in line for line in automation.splitlines())
        assert any('canPerformGestures' in line and '=false' in line for line in automation.splitlines())
    (release / 'package-checks.json').write_text(json.dumps({
        'version': VERSION, 'package': 'cn.keli.xiaoya.accounts', 'autofill_service': True,
        'edition': 'enhanced' if enhanced else 'standard', 'accessibility_service': enhanced,
        'no_uses_permissions': True, 'no_keys_or_test_classes_packaged': True,
        'signature_continuity': True, 'min_sdk': 28, 'target_sdk': 35,
        'sha256': hashlib.sha256(apk.read_bytes()).hexdigest(), 'device_tested': False,
        'badging': badging, 'manifest': manifest, 'autofill_configuration': service,
        'candidate_layout': candidate, 'inline_supported': True, 'automation_configuration': automation
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    print('APK_PACKAGE_CHECKS_PASSED', flush=True)


def build_edition(jdk, tools, android, edition):
    enhanced = edition == 'enhanced'
    build = BUILD / edition
    build.mkdir()
    release = ROOT / 'release' / f'XiaoyaAccountManager-v{VERSION}-{edition}-android'
    release.mkdir(parents=True, exist_ok=True)
    staged_app = build / 'app'
    shutil.copytree(APP, staged_app, ignore=shutil.ignore_patterns('__pycache__'))
    manifest = ET.parse(staged_app / 'AndroidManifest.xml').getroot()
    assert manifest.attrib['{http://schemas.android.com/apk/res/android}versionName'] == VERSION
    ns = '{http://schemas.android.com/apk/res/android}'
    if enhanced:
        application = manifest.find('application')
        application.set(ns + 'label', '小雅账号管家·增强测试')
        service = ET.SubElement(application, 'service', {ns+'name': '.AutomationService', ns+'exported':'true',
            ns+'label':'小雅可选切号辅助', ns+'permission':'android.permission.BIND_ACCESSIBILITY_SERVICE'})
        intent = ET.SubElement(service, 'intent-filter')
        ET.SubElement(intent, 'action', {ns+'name':'android.accessibilityservice.AccessibilityService'})
        ET.SubElement(service, 'meta-data', {ns+'name':'android.accessibilityservice', ns+'resource':'@xml/automation_service'})
    else:
        (staged_app / 'res/xml/automation_service.xml').unlink()
    ET.register_namespace('android', 'http://schemas.android.com/apk/res/android')
    ET.ElementTree(manifest).write(staged_app / 'AndroidManifest.xml', encoding='utf-8', xml_declaration=True)
    classes, generated, dex = (build / n for n in ('classes', 'generated', 'dex'))
    for folder in (classes, generated, dex): folder.mkdir(exist_ok=True)
    resources = build / 'resources.zip'
    unsigned = build / 'unsigned.apk'
    run([tools / 'aapt2.exe', 'compile', '--dir', staged_app / 'res', '-o', resources])
    run([tools / 'aapt2.exe', 'link', '-I', android, '--manifest', staged_app / 'AndroidManifest.xml',
         '--java', generated, '-o', unsigned, resources])
    config = generated / 'cn/keli/xiaoya/accounts/BuildConfig.java'
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text('package cn.keli.xiaoya.accounts; public final class BuildConfig { public static final boolean ENHANCED = '
        + str(enhanced).lower() + '; }\n', encoding='utf-8')
    sources = list((staged_app / 'src').rglob('*.java')) + list(generated.rglob('*.java'))
    if enhanced: sources += list((staged_app / 'enhanced').rglob('*.java'))
    source_list = build / 'sources.txt'
    source_list.write_text('\n'.join('"' + str(p).replace('\\', '/') + '"' for p in sources), encoding='utf-8')
    run([jdk / 'bin/javac.exe', '--release', '8', '-encoding', 'UTF-8', '-cp', android,
         '-d', classes, '@' + str(source_list)])
    jar = build / 'classes.jar'
    with zipfile.ZipFile(jar, 'w', zipfile.ZIP_DEFLATED) as z:
        for p in classes.rglob('*.class'): z.write(p, p.relative_to(classes))
    run([jdk / 'bin/java.exe', '-cp', tools / 'lib/d8.jar', 'com.android.tools.r8.D8',
         '--min-api', '28', '--lib', android, '--output', dex, jar])
    with zipfile.ZipFile(unsigned, 'a', zipfile.ZIP_DEFLATED) as z:
        for p in dex.glob('classes*.dex'): z.write(p, p.name)
    aligned = build / 'aligned.apk'
    run([tools / 'zipalign.exe', '-f', '4', unsigned, aligned])
    key, env = signing(jdk)
    apk = release / f'XiaoyaAccountManager-v{VERSION}-{edition}-android.apk'
    staged_apk = build / apk.name
    run([jdk / 'bin/java.exe', '-jar', tools / 'lib/apksigner.jar', 'sign', '--ks', key,
         '--ks-key-alias', 'xiaoya', '--ks-pass', 'env:XIAOYA_ANDROID_SIGNING_PASSWORD',
         '--key-pass', 'env:XIAOYA_ANDROID_SIGNING_PASSWORD', '--out', staged_apk, aligned], env)
    run([jdk / 'bin/java.exe', '-jar', tools / 'lib/apksigner.jar', 'verify', '--verbose', '--print-certs', staged_apk])
    run([tools / 'zipalign.exe', '-c', '4', staged_apk])
    verify_package(tools, staged_apk, release, enhanced)
    shutil.copy2(staged_apk, apk)
    digest = hashlib.sha256(apk.read_bytes()).hexdigest()
    apk.with_suffix('.apk.sha256').write_text(digest + '  ' + apk.name + '\n', encoding='ascii')
    if (APP / 'README.md').exists(): shutil.copy2(APP / 'README.md', release / '手机安装与使用说明.md')
    if (APP / 'ROADMAP.md').exists(): shutil.copy2(APP / 'ROADMAP.md', release / '长期路线与接口交接.md')
    details = {'version': VERSION, 'package': 'cn.keli.xiaoya.accounts', 'minimum_android': '9',
               'target_app': 'com.ccnu.jx.xiaoya', 'personal_test_no_activation': True,
               'edition':edition, 'mode': 'optional_accessibility_and_autofill' if enhanced else 'android_autofill_user_confirmation',
               'accessibility_service': enhanced, 'version_code':600,
               'sha256': digest, 'bytes': apk.stat().st_size, 'device_tested': False}
    (release / 'release-info.json').write_text(json.dumps(details, ensure_ascii=False, indent=2), encoding='utf-8')
    print('ANDROID_APK', apk, flush=True)
    print('APK_SHA256', digest, flush=True)
    print('APK_BYTES', apk.stat().st_size, flush=True)
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--test-only', action='store_true')
    parser.add_argument('--edition', choices=('standard','enhanced','both'), default='both')
    args=parser.parse_args(); jdk=java_home()
    test(jdk)
    if not args.test_only:
        if not (SDK / 'android-35/android.jar').is_file() or not (SDK / 'android-15/aapt2.exe').is_file():
            raise RuntimeError('请先运行android/tools/bootstrap_sdk.py准备校验过的官方构建工具')
        if not str(BUILD).isascii(): raise RuntimeError('请将TEMP和TMP设置为纯英文目录后重新构建')
        tools=BUILD/'tools'; shutil.copytree(SDK/'android-15',tools)
        android=BUILD/'android.jar'; shutil.copy2(SDK/'android-35/android.jar',android)
        for edition in (('standard','enhanced') if args.edition=='both' else (args.edition,)):
            build_edition(jdk,tools,android,edition)
    # Only remove the fresh staging directory created by this invocation.
    if BUILD.resolve().parent == Path(tempfile.gettempdir()).resolve() and BUILD.name.startswith('xiaoya-android-'):
        shutil.rmtree(BUILD)


if __name__ == '__main__': main()
