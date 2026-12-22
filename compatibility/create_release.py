"""Create a distributable ZIP from an allowlist; never include data/profiles."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile
try:
    from .xiaoya_improvements import VERSION, EXECUTABLE
except ImportError:
    from xiaoya_improvements import VERSION, EXECUTABLE


def create(package, output):
    if VERSION.startswith('0.3.'):
        raise RuntimeError('0.3版请使用源码根目录build_release.py，旧发布器不包含完整授权和归档流程。')
    package, output = Path(package).resolve(), Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    prefix = f'XiaoyaCourseHelper-v{VERSION}-win-x64/'
    names = ['XiaoyaCourseHelper.exe', EXECUTABLE, '依赖版本.txt', '使用说明.md', '改进说明.txt']
    names += [f'账号{number}.cmd' for number in range(1, 5)]
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        hashes = {}
        for name in names:
            archive.write(package / name, prefix + name)
            hashes[name] = hashlib.sha256((package / name).read_bytes()).hexdigest()
        for path in (package / '_internal').rglob('*'):
            if path.is_file():
                name = path.relative_to(package).as_posix()
                archive.write(path, prefix + name)
                hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        archive.writestr(prefix + 'SHA256.json', json.dumps(hashes, ensure_ascii=False, indent=2))
    with zipfile.ZipFile(output) as archive:
        assert not any('/data/' in name or '/browser/' in name or name.endswith('login.dat') for name in archive.namelist())
    print('Release ZIP:', output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('package', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    create(args.package, args.output)
