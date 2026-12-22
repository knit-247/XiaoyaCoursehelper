"""Build a patched executable from an unmodified 0.2.0 release; no private data."""
import argparse
import hashlib
import io
import marshal
from pathlib import Path
import struct
import sys
import tempfile
import zlib
from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader
try:
    from .xiaoya_improvements import EXECUTABLE, VERSION
except ImportError:
    from xiaoya_improvements import EXECUTABLE, VERSION

EXPECTED_BASELINE = 'f4ba17ba53f0137a189169331c1ccdde02ed15b4059926cd0a5e4220eb8700a2'


def build(package, output=None):
    if VERSION.startswith('0.3.'):
        raise RuntimeError('0.3版必须从完整源码运行build_release.py，不能重封旧EXE。')
    package = Path(package).resolve()
    source = package / 'XiaoyaCourseHelper.exe'
    output = Path(output).resolve() if output else package / EXECUTABLE
    if output == source: raise ValueError('不能覆盖原版exe')
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != EXPECTED_BASELINE:
        raise RuntimeError('原版exe与0.2.0基线不一致；请使用原始发布包，或在源码项目接入补丁。')
    position = data.rfind(b'MEI\x0c\x0b\x0a\x0b\x0e')
    magic, size, toc_offset, toc_size, version, lib = struct.unpack('!8sIIII64s', data[position:position+88])
    if version != sys.version_info.major * 100 + sys.version_info.minor:
        raise RuntimeError('构建Python版本必须与原包一致：本包需要Python3.14')
    base = position + 88 - size
    archive = CArchiveReader(str(source))
    old_pyz = archive.extract('PYZ.pyz')
    with tempfile.TemporaryDirectory(prefix='xiaoya-build-') as temporary:
        path = Path(temporary) / 'original.pyz'
        path.write_bytes(old_pyz)
        pyz = ZlibArchiveReader(str(path))
        plugin = compile((Path(__file__).parent / 'xiaoya_improvements.py').read_text(encoding='utf-8'), 'xiaoya_improvements.py', 'exec')
        body = io.BytesIO()
        body.write(old_pyz[:17])
        toc = []
        for name, (kind, offset, length) in pyz.toc.items():
            blob = old_pyz[offset:offset+length]
            toc.append((name, (kind, body.tell(), len(blob))))
            body.write(blob)
        blob = zlib.compress(marshal.dumps(plugin), 6)
        toc.append(('xiaoya_improvements', (0, body.tell(), len(blob))))
        body.write(blob)
        offset = body.tell()
        body.write(marshal.dumps(toc))
        body.seek(8)
        body.write(struct.pack('!i', offset))
        new_pyz = body.getvalue()
        original_app = marshal.loads(archive.extract('app'))
        assert original_app.co_consts.count('__main__') == 1
        deferred = original_app.replace(co_consts=tuple('__original_main_deferred__' if c == '__main__' else c for c in original_app.co_consts))
        app = compile('import marshal as _marshal\nexec(_marshal.loads(' + repr(marshal.dumps(deferred))
                      + '))\nfrom xiaoya_improvements import install\ninstall(globals())\n'
                        'if __name__ == "__main__":\n    main()\n', 'xiaoya_fixed_entry.py', 'exec')
        replacements = {'PYZ.pyz': new_pyz, 'app': marshal.dumps(app)}
        body, records = io.BytesIO(), []
        cursor = base + toc_offset
        while cursor < base + toc_offset + toc_size:
            n, start, length, raw, compressed, kind = struct.unpack('!IIIIBc', data[cursor:cursor+18])
            name_bytes = data[cursor+18:cursor+n]
            name = name_bytes.rstrip(b'\0').decode()
            blob = data[base+start:base+start+length]
            if name in replacements:
                raw = len(replacements[name])
                blob = zlib.compress(replacements[name]) if compressed else replacements[name]
            records.append(struct.pack('!IIIIBc', n, body.tell(), len(blob), raw, compressed, kind) + name_bytes)
            body.write(blob)
            cursor += n
        offset = body.tell()
        table = b''.join(records)
        body.write(table)
        body.write(struct.pack('!8sIIII64s', magic, body.tell()+88, offset, len(table), version, lib))
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data[:base]+body.getvalue())
        built = CArchiveReader(str(output))
        for name in archive.toc:
            if name not in replacements: assert built.extract(name) == archive.extract(name), name
        verify_path = Path(temporary) / 'verify.pyz'
        verify_path.write_bytes(built.extract('PYZ.pyz'))
        verified = ZlibArchiveReader(str(verify_path))
        for name in pyz.toc:
            assert marshal.dumps(verified.extract(name)) == marshal.dumps(pyz.extract(name)), name
    print('Built:', output)
    print('SHA256:', hashlib.sha256(output.read_bytes()).hexdigest())
    print('Verified: original modules and bootloader unchanged; additive module and app entry bridge only.')
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('package', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    build(args.package, args.output)
