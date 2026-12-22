"""Load the supplied package's modules for isolated compatibility tests."""
import importlib.abc
import importlib.util
import marshal
import os
from pathlib import Path
import sys
import tempfile
from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader

PACKAGE = Path(os.environ.get('XIAOYA_PACKAGE', r'D:\XiaoyaCourseHelper-v0.2.0-win-x64\XiaoyaCourseHelper-v0.2.0-win-x64')).resolve()
_temporary = tempfile.TemporaryDirectory(prefix='xiaoya-test-archive-')
archive = CArchiveReader(str(PACKAGE / 'XiaoyaCourseHelper.exe'))
_path = Path(_temporary.name) / 'original.pyz'
_path.write_bytes(archive.extract('PYZ.pyz'))
pyz = ZlibArchiveReader(str(_path))


class Loader(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path=None, target=None):
        if name not in ('models', 'runtime', 'credentials', 'login', 'browser_adapter', 'worker'):
            return None
        return importlib.util.spec_from_loader(name, self)
    def create_module(self, spec): return None
    def exec_module(self, module):
        module.__file__ = str(PACKAGE / '_internal' / (module.__name__ + '.py'))
        exec(pyz.extract(module.__name__), module.__dict__)


sys.meta_path.insert(0, Loader())
import models
import credentials
import login
import browser_adapter
import worker

ORIGINAL_LOGIN_ATTEMPT = login.LoginForm.attempt
app_namespace = {'__name__': 'xiaoya_offline_app', '__file__': str(PACKAGE / 'app.py')}
exec(marshal.loads(archive.extract('app')), app_namespace)
from compatibility.xiaoya_improvements import install
install(app_namespace)
