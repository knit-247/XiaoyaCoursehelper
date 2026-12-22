"""Execute the real UI/worker smoke test using the release's frozen runtime."""
import argparse
import io
import marshal
from pathlib import Path
import struct
import subprocess
import sys
import zlib
from PyInstaller.archive.readers import CArchiveReader


def check(package, artifacts):
    package, artifacts = Path(package).resolve(), Path(artifacts).resolve()
    artifacts.mkdir(parents=True, exist_ok=True)
    from compatibility.xiaoya_improvements import EXECUTABLE
    source = package / EXECUTABLE
    archive = CArchiveReader(str(source))
    entry = artifacts / 'built-app-entry.bin'
    entry.write_bytes(archive.extract('app'))
    report, error_path = artifacts / 'frozen-smoke.json', artifacts / 'frozen-smoke-error.txt'
    repo = Path(__file__).resolve().parent.parent
    code = ('import sys,traceback\nfrom pathlib import Path\nsys.path.insert(0,' + repr(str(repo)) + ')\n'
            'try:\n from compatibility.frozen_smoke import run\n run(' + repr(str(entry)) + ',' + repr(str(report)) + ')\n'
            'except Exception:\n Path(' + repr(str(error_path)) + ").write_text(traceback.format_exc(),encoding='utf-8')\n raise SystemExit(1)\n")
    replacement = marshal.dumps(compile(code, 'xiaoya_build_check.py', 'exec'))
    data = source.read_bytes()
    cookie = data.rfind(b'MEI\x0c\x0b\x0a\x0b\x0e')
    magic, size, offset, length, version, lib = struct.unpack('!8sIIII64s', data[cookie:cookie+88])
    base = cookie + 88 - size
    body, records = io.BytesIO(), []
    cursor = base + offset
    while cursor < base + offset + length:
        n, start, compressed_length, raw, compressed, kind = struct.unpack('!IIIIBc', data[cursor:cursor+18])
        name = data[cursor+18:cursor+n]
        blob = data[base+start:base+start+compressed_length]
        if name.rstrip(b'\0') == b'app':
            raw = len(replacement)
            blob = zlib.compress(replacement) if compressed else replacement
        records.append(struct.pack('!IIIIBc', n, body.tell(), len(blob), raw, compressed, kind) + name)
        body.write(blob)
        cursor += n
    offset = body.tell()
    toc = b''.join(records)
    body.write(toc)
    body.write(struct.pack('!8sIIII64s', magic, body.tell()+88, offset, len(toc), version, lib))
    diagnostic = package / 'XiaoyaCourseHelper-check.exe'
    diagnostic.write_bytes(data[:base]+body.getvalue())
    result = subprocess.run([str(diagnostic)], timeout=30)
    if result.returncode:
        raise RuntimeError(error_path.read_text(encoding='utf-8') if error_path.exists() else f'Check exited {result.returncode}')
    print(report.read_text(encoding='utf-8'))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('package', type=Path)
    parser.add_argument('--artifacts', type=Path, default=Path('artifacts'))
    args = parser.parse_args()
    check(args.package, args.artifacts)
