"""Per-instance credentials protected by the current Windows user's DPAPI key."""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
import json
import os
from pathlib import Path


class CredentialError(Exception):
    pass


@dataclass
class Credentials:
    username: str = field(repr=False)
    password: str = field(repr=False)
    enabled: bool = True


class _Blob(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def _crypt(data: bytes, decrypt: bool = False) -> bytes:
    if os.name != 'nt':
        raise CredentialError('登录资料加密保存需要 Windows。')
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buffer = ctypes.create_string_buffer(data)
    source = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = _Blob()
    if decrypt:
        fn = crypt.CryptUnprotectData
        fn.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
        args = [ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)]
    else:
        fn = crypt.CryptProtectData
        fn.argtypes = [ctypes.POINTER(_Blob), wintypes.LPCWSTR, ctypes.c_void_p,
                       ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
        args = [ctypes.byref(source), 'XiaoyaCourseHelper', None, None, None, 1, ctypes.byref(target)]
    fn.restype = wintypes.BOOL
    if not fn(*args):
        raise CredentialError('无法读取或加密登录资料；请在这台电脑重新设置账号密码。')
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))


class CredentialStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> Credentials | None:
        if not self.path.exists():
            return None
        try:
            record = json.loads(self.path.read_text(encoding='utf-8'))
            if record['version'] != 1:
                raise ValueError()
            data = json.loads(_crypt(base64.b64decode(record['protected'], validate=True), decrypt=True))
            if (not isinstance(data['username'], str) or not data['username'].strip()
                    or not isinstance(data['password'], str) or not data['password']
                    or not isinstance(data['enabled'], bool)):
                raise ValueError()
            return Credentials(**data)
        except Exception:
            raise CredentialError('本机登录资料无法解密或已损坏，请打开登录设置重新保存。') from None

    def save(self, credentials: Credentials):
        if not credentials.username.strip() or not credentials.password:
            raise CredentialError('请填写账号和密码。')
        data = json.dumps({'username': credentials.username.strip(), 'password': credentials.password,
                           'enabled': bool(credentials.enabled)}, ensure_ascii=False).encode('utf-8')
        record = {'version': 1, 'protected': base64.b64encode(_crypt(data)).decode('ascii')}
        temp = self.path.with_suffix('.tmp')
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp.write_text(json.dumps(record), encoding='utf-8')
            os.replace(temp, self.path)
        except OSError:
            raise CredentialError('无法保存登录资料，请确认程序文件夹可以写入。') from None

    def clear(self):
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            raise CredentialError('无法删除登录资料，请确认文件夹可以写入。') from None
