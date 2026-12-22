"""Explicit, reversible account switch; callers must own the browser thread."""
from datetime import datetime
from pathlib import Path
import tempfile
import uuid

from credentials import CredentialStore
from models import QueueStore, TaskQueue


def prepare_switch(directory: Path, credentials, close_browser):
    """Stage new credentials, close the browser, then back up the old workspace."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / 'account-switch.pending'
    if marker.exists():
        raise RuntimeError('上次账号切换尚未恢复，请先从account-backups还原完整资料。')
    with tempfile.TemporaryDirectory(prefix='.account-switch-', dir=directory) as temp:
        staging = Path(temp)
        store = CredentialStore(staging / 'login.dat')
        store.save(credentials)
        saved = store.load()
        if (saved is None or saved.username != credentials.username.strip()
                or saved.password != credentials.password or saved.enabled != credentials.enabled):
            raise RuntimeError('新账号登录资料保存校验失败，原数据未更改。')
        QueueStore(staging / 'queue.json').save(TaskQueue())
        close_browser()
        backups = directory / 'account-backups'
        backups.mkdir(exist_ok=True)
        backup = backups / (datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8])
        backup.mkdir()
        # A crash or interrupted rollback must never load a mixed workspace.
        marker.write_text(backup.name, encoding='utf-8')
        moved, installed = [], []
        try:
            # Moving a closed profile preserves cookies, storage and service
            # workers for manual restoration, with no cross-account reuse.
            for name in ('queue.json', 'login.dat', 'browser', 'quizzes'):
                source = directory / name
                if source.exists():
                    source.replace(backup / name)
                    moved.append(name)
            for name in ('login.dat', 'queue.json'):
                (staging / name).replace(directory / name)
                installed.append(name)
            marker.unlink()
        except OSError:
            try:
                for name in installed:
                    (directory / name).unlink()
                for name in reversed(moved):
                    (backup / name).replace(directory / name)
                marker.unlink(missing_ok=True)
            except OSError:
                raise RuntimeError('切换未完成；原资料仍保留在account-backups，请关闭本实例后从备份恢复，不要继续读取任务。') from None
            raise RuntimeError('账号切换未完成，原资料已恢复。请关闭此实例的专用浏览器后重试。') from None
        return backup
