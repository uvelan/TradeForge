"""User-scoped Windows protection for optional broker credentials."""
import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile

from pydantic import Field

from .. import db
from .contracts import Input

MAX_BYTES = 16384
_DPAPI_API = None


class Credentials(Input):
    api_key: str = Field(pattern=r"^[A-Za-z0-9]{4,128}$", repr=False)
    api_secret: str = Field(pattern=r"^[A-Za-z0-9_-]{6,256}$", repr=False)
    user_id: str = Field(pattern=r"^[A-Za-z0-9]{3,32}$", repr=False)


class UpstoxToken(Input):
    token: str = Field(pattern=r"^[A-Za-z0-9._~+/-]{12,4096}={0,2}$", repr=False)


def path(provider="Kite"):
    if os.name != "nt" or not os.environ.get("LOCALAPPDATA"):
        return None
    folder = Path(os.environ["LOCALAPPDATA"])
    if not folder.is_absolute():
        return None
    profile = os.path.normcase(str(Path(db.DATABASE).resolve()))
    name = hashlib.sha256(profile.encode()).hexdigest()
    return folder / "TradeForge" / provider / (name + ".bin")


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def _bind_dpapi():
    global _DPAPI_API
    if _DPAPI_API is not None:
        return _DPAPI_API
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    blob_ptr = ctypes.POINTER(Blob)
    crypt.CryptProtectData.argtypes = [
        blob_ptr,
        wintypes.LPCWSTR,
        blob_ptr,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        blob_ptr,
    ]
    crypt.CryptProtectData.restype = wintypes.BOOL
    crypt.CryptUnprotectData.argtypes = [
        blob_ptr,
        ctypes.POINTER(wintypes.LPWSTR),
        blob_ptr,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        blob_ptr,
    ]
    crypt.CryptUnprotectData.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    _DPAPI_API = (crypt, kernel)
    return _DPAPI_API


def _is_reparse(info):
    return bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _check_target(target):
    if target.is_symlink() or target.resolve() != target:
        raise OSError("Linked credential storage")
    try:
        info = target.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or _is_reparse(info):
        raise OSError("Unsafe credential storage")
    return info


def _read_vault(target):
    info = _check_target(target)
    if info is None:
        return None
    if info.st_size > MAX_BYTES:
        raise OSError("Unsafe credential storage")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(target, flags)
    try:
        opened = os.fstat(fd)
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                or opened.st_size > MAX_BYTES or _is_reparse(opened)
                or (info.st_dev, info.st_ino) != (opened.st_dev, opened.st_ino)):
            raise OSError("Unsafe credential storage")
        chunks = bytearray()
        while len(chunks) <= MAX_BYTES:
            chunk = os.read(fd, MAX_BYTES + 1 - len(chunks))
            if not chunk:
                break
            chunks.extend(chunk)
    finally:
        os.close(fd)
    if len(chunks) > MAX_BYTES:
        raise OSError("Invalid credential storage")
    return bytes(chunks)


def protect(data, scope, *, decrypt=False):
    # CRYPTPROTECT_UI_FORBIDDEN only. Never enable machine-wide decryption.
    src_buf = ctypes.create_string_buffer(data, len(data))
    salt_buf = ctypes.create_string_buffer(scope, len(scope))
    value = Blob(len(data), ctypes.addressof(src_buf))
    salt = Blob(len(scope), ctypes.addressof(salt_buf))
    result = Blob()
    crypt, kernel = _bind_dpapi()
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    try:
        if not fn(ctypes.byref(value), None, ctypes.byref(salt), None, None, 1, ctypes.byref(result)):
            raise OSError("Windows could not open the credential store")
        if not result.data:
            if result.size:
                raise OSError("Windows could not open the credential store")
            return b""
        return ctypes.string_at(result.data, result.size)
    finally:
        if result.data:
            try:
                if result.size:
                    ctypes.memset(result.data, 0, result.size)
            finally:
                kernel.LocalFree(result.data)
        if not decrypt and len(data):
            ctypes.memset(src_buf, 0, len(data))


def load(*, upstox=False):
    target = path("Upstox") if upstox else path()
    if target is None:
        return None
    raw = _read_vault(target)
    if raw is None:
        return None
    data = protect(raw, target.stem.encode(), decrypt=True)
    return (UpstoxToken if upstox else Credentials).model_validate_json(data)


def save(credentials):
    target = path("Upstox") if isinstance(credentials, UpstoxToken) else path()
    if target is None:
        raise OSError("Windows account protection unavailable")
    _check_target(target)
    sealed = protect(credentials.model_dump_json().encode(), target.stem.encode())
    if not sealed or len(sealed) > MAX_BYTES:
        raise OSError("Invalid credential storage size")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.parent.is_symlink() or target.parent.resolve() != target.parent:
        raise OSError("Linked credential directory")
    handle = NamedTemporaryFile(dir=target.parent, delete=False)
    tmp = Path(handle.name)
    try:
        with handle:
            handle.write(sealed)
            handle.flush()
            os.fsync(handle.fileno())
        _check_target(target)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def forget(*, upstox=False):
    target = path("Upstox") if upstox else path()
    if target is not None:
        if target.is_symlink() or target.resolve() != target:
            raise OSError("Linked credential storage")
        try:
            info = target.lstat()
        except FileNotFoundError:
            return
        if _is_reparse(info):
            raise OSError("Linked credential storage")
        target.unlink(missing_ok=True)
