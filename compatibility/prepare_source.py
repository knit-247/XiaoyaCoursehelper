"""Insert the additive bridge into an original source checkout (not a release)."""
import argparse
import ast
from pathlib import Path
import shutil
try:
    from .xiaoya_improvements import VERSION
except ImportError:
    from xiaoya_improvements import VERSION


def prepare(project):
    project = Path(project).resolve()
    app = project / 'app.py'
    required = ['app.py', 'worker.py', 'browser_adapter.py', 'models.py', 'login.py', 'credentials.py']
    missing = [name for name in required if not (project / name).is_file()]
    if missing:
        raise RuntimeError('请指定原始源码目录，缺少：' + ', '.join(missing))
    source = app.read_text(encoding='utf-8-sig')
    marker = '# Xiaoya compatibility bridge'
    target = project / 'compatibility'
    target.mkdir(exist_ok=True)
    for name in ['__init__.py', 'xiaoya_improvements.py']:
        src, dst = Path(__file__).parent / name, target / name
        if src.resolve() != dst.resolve(): shutil.copy2(src, dst)
    model_file = project / 'models.py'
    model_source = model_file.read_text(encoding='utf-8-sig')
    for node in ast.parse(model_source).body:
        if (isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'VERSION' for t in node.targets)
                and isinstance(node.value, ast.Constant) and node.value.value in ('0.2.0', '0.2.1-fix1', '0.2.2-fix1', '0.2.2-fix2', '0.2.2-fix3', VERSION)):
            model_lines = model_source.splitlines(keepends=True)
            model_lines[node.lineno-1:node.end_lineno] = [f"VERSION = {VERSION!r}\n"]
            model_file.write_text(''.join(model_lines), encoding='utf-8')
            break
    if marker in source:
        print('Bridge already installed; compatibility module updated.')
        return
    guards = [node for node in ast.parse(source).body if isinstance(node, ast.If)
              and isinstance(node.test, ast.Compare) and isinstance(node.test.left, ast.Name)
              and node.test.left.id == '__name__' and len(node.test.comparators) == 1
              and isinstance(node.test.comparators[0], ast.Constant)
              and node.test.comparators[0].value == '__main__']
    if len(guards) != 1:
        raise RuntimeError('app.py入口无法唯一识别，请手动在调用main()之前接入install(globals())。')
    lines = source.splitlines(keepends=True)
    bridge = (marker + '\nfrom compatibility.xiaoya_improvements import install as _install_xiaoya\n'
              '_install_xiaoya(globals())\n\n')
    lines.insert(guards[0].lineno - 1, bridge)
    app.write_text(''.join(lines), encoding='utf-8')
    print('Bridge installed. Review git diff, commit app.py/models.py, then use the original source build script.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('project', type=Path)
    prepare(parser.parse_args().project)
