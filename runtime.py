"""Program and instance paths, with an exclusive lock for each instance."""
from pathlib import Path
import sys


def root_dir() -> Path:
    return Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent


def instance_dir(instance: int, data_dir: Path | None = None) -> Path:
    if instance not in range(1, 5):
        raise ValueError('实例必须是1到4')
    base = root_dir() / 'data' if data_dir is None else Path(data_dir)
    return base / f'instance-{instance}'


class InstanceLock:
    def __init__(self, directory: Path):
        self.path = directory / 'instance.lock'
        self.file = None

    def acquire(self):
        import msvcrt
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.file = self.path.open('a+b')
        except OSError as exc:
            raise RuntimeError('无法创建本机资料目录，请检查该目录的写入权限。') from exc
        try:
            # Do not read byte zero: Windows denies reads of another process's
            # locked byte before locking() can produce the expected conflict.
            self.file.seek(0, 2)
            if self.file.tell() == 0:
                self.file.write(b'0')
                self.file.flush()
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.file.close()
            self.file = None
            raise RuntimeError('这个实例已经打开。请使用已有窗口，或打开另一个账号实例。')

    def release(self):
        if self.file:
            import msvcrt
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            self.file.close()
            self.file = None
