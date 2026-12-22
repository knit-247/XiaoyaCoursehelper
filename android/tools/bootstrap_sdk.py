"""Fetch checksum-pinned Android build dependencies from Google's repository."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SDK = ROOT / 'output/android-sdk'
PACKAGES = (
    ('platform-35_r02.zip', '0bb560a90a7a2cbd0dd8348224d518b638fe7949'),
    ('build-tools_r35_windows.zip', 'af059bb67cf7786f45ee0db85e2d24985df1b4b6'),
)


def fetch(item):
    filename, checksum = item
    SDK.mkdir(parents=True, exist_ok=True)
    archive = SDK / filename
    if not archive.exists():
        temporary = archive.with_suffix('.download')
        urllib.request.urlretrieve('https://dl.google.com/android/repository/' + filename, temporary)
        temporary.replace(archive)
    if hashlib.sha1(archive.read_bytes()).hexdigest() != checksum:
        raise RuntimeError('Android工具包校验失败：' + filename)
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if not (SDK / name).resolve().is_relative_to(SDK.resolve()):
                raise RuntimeError('工具包存在越界路径')
        z.extractall(SDK)
    print('SDK_VERIFIED', filename, archive.stat().st_size, flush=True)


if __name__ == '__main__':
    list(ThreadPoolExecutor(2).map(fetch, PACKAGES))
