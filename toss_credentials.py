"""User-scoped Windows storage for a saved Toss login."""

import ctypes
import json
import os
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile


class StorageError(Exception):
    pass


@dataclass(frozen=True)
class Login:
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)
    token: str = field(repr=False)
    expires_at: float


class Blob(ctypes.Structure):
    _fields_ = (("size", wintypes.DWORD), ("data", ctypes.c_void_p))


def login_path():
    directory = os.environ.get("LOCALAPPDATA")
    if os.name == "nt" and directory and Path(directory).is_absolute():
        return Path(directory) / "AllBlue" / "toss-login.bin"
    return None


def _protect(data, encrypt):
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.c_void_p))
    result = Blob()
    crypt = ctypes.WinDLL("crypt32")
    function = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    function.argtypes = (ctypes.POINTER(Blob), wintypes.LPCWSTR if encrypt else ctypes.c_void_p,
                         ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob))
    function.restype = wintypes.BOOL
    if not function(ctypes.byref(source), "AllBlue Toss login" if encrypt else None,
                    None, None, None, 1, ctypes.byref(result)):
        raise StorageError("Windows에서 저장된 API 인증정보에 접근하지 못했어요.")
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes = (ctypes.c_void_p,)
    free.restype = ctypes.c_void_p
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        free(result.data)


@contextmanager
def locked_login():
    path = login_path()
    if path is None:
        yield None
        return
    import msvcrt

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_suffix(".lock").open("a+b") as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield path
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        raise StorageError("Windows 저장소에 접근하지 못했어요. 다른 AllBlue 창을 닫고 다시 시도해 주세요.") from None


def load_login(path):
    if path is None or not path.is_file():
        return None
    try:
        client, secret, token, expires = json.loads(_protect(path.read_bytes(), False))
        if not all(isinstance(value, str) and value for value in (client, secret, token)):
            raise ValueError
        return Login(client, secret, token, float(expires))
    except (OSError, TypeError, ValueError):
        raise StorageError("저장된 API를 읽지 못했어요. 다시 입력해 주세요.") from None


def save_login(path, login):
    encrypted = _protect(json.dumps([login.client_id, login.client_secret, login.token, login.expires_at]).encode(), True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(encrypted)
        os.replace(temporary, path)
    except OSError:
        raise StorageError("API 인증정보를 Windows에 저장하지 못했어요.") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def forget_login():
    with locked_login() as path:
        if path is not None:
            path.unlink(missing_ok=True)
