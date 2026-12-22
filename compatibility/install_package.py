"""Update the four launchers while keeping the original executable/data."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import re
try:
    from .xiaoya_improvements import VERSION, EXECUTABLE
except ImportError:
    from xiaoya_improvements import VERSION, EXECUTABLE


def install(package, artifacts):
    package, artifacts = Path(package).resolve(), Path(artifacts).resolve()
    assert (package / EXECUTABLE).is_file()
    validation = json.loads((artifacts / 'frozen-smoke.json').read_text(encoding='utf-8'))
    assert validation['version'] == VERSION and validation['worker_and_ui_shutdown'] == 'passed'
    backup = package / 'backup-v0.2.0-launchers'
    backup.mkdir(exist_ok=True)
    readme = package / '使用说明.md'
    if readme.exists():
        if not (backup / readme.name).exists(): shutil.copy2(readme, backup / readme.name)
        original = (backup / readme.name).read_text(encoding='utf-8')
        prefix = (f'# XyaFlow 学习工作台 {VERSION}\n\n'
                  '本版新增“一键登录并读取队列”。未设置账号时会先打开登录设置；在本机填写账号密码、勾选自动登录并保存后继续读取。\n\n'
                  '读取后自动选中未完成自主观看任务，包括视频、PPT、参考书等。4倍速可直接选择；起始核实当前课程、资源和已有进度；非视频等待平台✅并复核后继续。\n\n'
                  '原版、旧启动入口和原说明已备份，data目录保持不变。以下保留原版的功能范围与平台完成核验说明。\n\n---\n\n')
        readme.write_text(prefix + original, encoding='utf-8')
    changed = []
    for entry in package.glob('账号*.cmd'):
        data = entry.read_bytes()
        new = re.sub(rb'"XiaoyaCourseHelper(?:-fixed|-v[\w.-]+)?\.exe"', ('"' + EXECUTABLE + '"').encode('ascii'), data)
        if new != data:
            if not (backup / entry.name).exists(): shutil.copy2(entry, backup / entry.name)
            entry.write_bytes(new)
            changed.append(entry.name)
    manifest_path = package / 'SHA256.json'
    if manifest_path.exists():
        if not (backup / manifest_path.name).exists(): shutil.copy2(manifest_path, backup / manifest_path.name)
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        for name in changed + [EXECUTABLE, '使用说明.md']:
            manifest[name] = hashlib.sha256((package / name).read_bytes()).hexdigest()
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    text = (f'XyaFlow 学习工作台 {VERSION}\n\n关闭旧版后，从原账号1至4入口启动，标题应显示{VERSION}。\n'
            '点击“一键登录并读取队列”；首次会打开登录设置，填写、勾选自动登录并保存后继续。\n'
            '队列选中未完成自主观看任务，含视频、PPT、参考书等；作业、测验保持手动处理。4倍速可直接选。\n'
            '每项开始核实课程、资源、已有观看百分比及视频起始位置，不清零已有进度。\n'
            '资料按平台要求等待，连续显示✅并复核后才继续；读取失败会有限恢复登录并返回本项。\n'
            '无进度条PPT单独处理预览确认，逐项读取实际最低/已学习时长，不统一按2分钟。\n'
            '视频播完后等待平台进度；仍不足100%时正常重播并用1倍播放，每次运行最多2次。\n'
            '剩余画面按所选倍速少于60秒时，当前视频先用1倍；平台100%且完成状态复核通过才继续。\n'
            '连续阅读期间不刷新或离开；隐藏、重载或登录恢复后重新连续等待，✅在原页复核。\n'
            '新建笔记等参考资料同样处理；点击完成若提示观看时间不足，会继续等待并按平台提示重试。\n'
            '本版修正多层面包屑的课程匹配；保存登录资料后会重新读取校验，各账号实例独立保存。\n'
            '原exe和旧启动入口已备份，data目录未修改。代码和Git移交说明在独立补丁仓库中。\n'
            '已完成离线浏览器、视频和资料流程及实际打包GUI测试；真实平台需首次运行核实。\n')
    (package / '改进说明.txt').write_text(text, encoding='utf-8')
    if manifest_path.exists():
        manifest['改进说明.txt'] = hashlib.sha256((package / '改进说明.txt').read_bytes()).hexdigest()
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('Launch entries updated:', len(changed))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('package', type=Path)
    parser.add_argument('--artifacts', type=Path, default=Path('artifacts'))
    args = parser.parse_args()
    install(args.package, args.artifacts)
