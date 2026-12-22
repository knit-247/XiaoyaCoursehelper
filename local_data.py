"""Keep one data directory per Windows user across client upgrades."""
import json
import os
from pathlib import Path

from credentials import CredentialError, _crypt
from licensing import LicenseError, LicenseManager, machine_code, normalize_machine
from runtime import InstanceLock


class LocalDataError(Exception):
    pass


class LocalDataStore:
    def __init__(self, base: Path | None = None, *, machine_provider=machine_code, public_key_path=None):
        if base is None:
            local = os.environ.get('LOCALAPPDATA')
            if not local:
                raise LocalDataError('无法找到当前 Windows 用户的本机设置目录。')
            base = Path(local) / 'XiaoyaCourseHelper'
        try:
            self.base = Path(base).resolve()
        except (OSError, ValueError, RuntimeError):
            raise LocalDataError('无法定位当前 Windows 用户的本机设置目录。') from None
        self.path = self.base / 'local-data.dpapi'
        self.machine_provider = machine_provider
        self.public_key_path = public_key_path

    def _local_machine(self) -> str:
        try:
            return normalize_machine(self.machine_provider())
        except LicenseError as exc:
            raise LocalDataError(str(exc)) from None

    def load(self) -> Path | None:
        try:
            encrypted = self.path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            raise LocalDataError('无法读取本机数据设置，请检查当前 Windows 用户是否可以访问设置目录。') from None
        try:
            record = json.loads(_crypt(encrypted, decrypt=True))
            if not isinstance(record, dict) or record.get('version') != 1:
                raise ValueError()
            directory = Path(record['data_dir'])
            if not directory.is_absolute():
                raise ValueError()
        except (CredentialError, KeyError, TypeError, ValueError):
            raise LocalDataError('无法读取本机数据设置，设置可能已损坏或属于其他 Windows 用户。') from None
        if record.get('machine') != self._local_machine():
            raise LocalDataError('本机数据设置的机器码与当前电脑不一致，请在原电脑使用该设置。')
        return self._require_directory(directory)

    @staticmethod
    def _require_directory(directory: Path) -> Path:
        try:
            resolved = directory.resolve(strict=True)
            if resolved.is_dir():
                return resolved
        except (OSError, ValueError, RuntimeError):
            pass
        raise LocalDataError('数据目录不存在或无法访问，请恢复该目录后重试。')

    def use_existing(self, directory: Path, *, require_license: bool = True) -> Path:
        try:
            source = self._require_directory(Path(directory))
            nested = source / 'data'
            data = source
            if nested.is_dir() and not (source / 'authorization.lic').is_file():
                data = self._require_directory(nested)
        except (OSError, TypeError):
            raise LocalDataError('无法访问所选目录，请选择旧版解压目录或 data 目录。') from None
        return self._choose(data, require_license=require_license)

    def use_default(self) -> Path:
        return self._choose(self.base / 'data', allow_empty=True)

    def _choose(self, directory: Path, *, allow_empty: bool = False, require_license: bool = True) -> Path:
        lock = InstanceLock(self.base)
        try:
            lock.acquire()
        except RuntimeError:
            raise LocalDataError('无法锁定本机数据设置目录，请检查写入权限或稍后重试。') from None
        try:
            return self._save_choice(directory, allow_empty=allow_empty, require_license=require_license)
        finally:
            lock.release()

    def _save_choice(self, directory: Path, *, allow_empty: bool, require_license: bool = True) -> Path:
        try:
            directory = directory.resolve()
            saved = self.load()
            if saved == directory:
                return directory
            if saved is not None:
                raise LocalDataError('已保存另外一个本机数据目录，请使用已有设置。')
            machine = self._local_machine()
            if allow_empty:
                directory.mkdir(exist_ok=True)
            if not allow_empty or any(directory.iterdir()):
                if (directory / 'authorization.lic').is_file() or require_license:
                    manager = LicenseManager(directory.parent, self.public_key_path, lambda: machine, data_dir=directory)
                    manager.verify_data_source()
                else:
                    has_app_marker = (
                        (directory / 'telemetry.json').is_file()
                        or (directory / 'school.json').is_file()
                        or (directory / 'instance-1').is_dir()
                    )
                    if not has_app_marker:
                        raise LocalDataError('所选目录不包含可识别的小雅助手资料，请选择旧版程序目录或 data 目录。')
            record = {'version': 1, 'machine': machine, 'data_dir': str(directory)}
            encrypted = _crypt(json.dumps(record, ensure_ascii=False).encode('utf-8'))
            temp = self.path.with_suffix('.tmp')
            temp.write_bytes(encrypted)
            os.replace(temp, self.path)
        except LicenseError as exc:
            raise LocalDataError(str(exc)) from None
        except (CredentialError, OSError, ValueError, RuntimeError):
            raise LocalDataError('无法保存本机数据设置，请检查数据目录和设置目录是否可以访问。') from None
        return directory
