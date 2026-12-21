"""User-scoped Windows protection for optional broker credentials."""
import ctypes
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import Field

from .. import db
from .contracts import Input


class Credentials(Input):
    api_key: str = Field(pattern=r"^[A-Za-z0-9]{4,128}$", repr=False)
    api_secret: str = Field(pattern=r"^[A-Za-z0-9_-]{6,256}$", repr=False)
    user_id: str = Field(pattern=r"^[A-Za-z0-9]{3,32}$", repr=False)


class UpstoxToken(Input):
    token: str = Field(pattern=r"^[A-Za-z0-9._~+/-]{12,4096}={0,2}$", repr=False)


def path(provider="Kite"):
    if os.name != "nt" or not os.environ.get("LOCALAPPDATA"):
        return None
    profile = os.path.normcase(str(Path(db.DATABASE).resolve()))
    name = hashlib.sha256(profile.encode()).hexdigest()
    return Path(os.environ["LOCALAPPDATA"]) / "TradeForge" / provider / (name + ".bin")


class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def protect(data, scope, *, decrypt=False):
    # CRYPTPROTECT_UI_FORBIDDEN only. Never enable machine-wide decryption.
    value = Blob(len(data), ctypes.cast(ctypes.c_char_p(data), ctypes.c_void_p))
    salt = Blob(len(scope), ctypes.cast(ctypes.c_char_p(scope), ctypes.c_void_p))
    result = Blob()
    crypt = ctypes.windll.crypt32
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not fn(ctypes.byref(value), None, ctypes.byref(salt), None, None, 1, ctypes.byref(result)):
        raise OSError("Windows could not open the credential store")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.memset(result.data, 0, result.size)
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))


def load(*, upstox=False):
    target = path("Upstox") if upstox else path()
    if target is None or not target.exists():
        return None
    data = protect(target.read_bytes(), target.stem.encode(), decrypt=True)
    return (UpstoxToken if upstox else Credentials).model_validate_json(data)


def save(credentials):
    target = path("Upstox") if isinstance(credentials, UpstoxToken) else path()
    if target is None:
        raise OSError("Windows account protection unavailable")
    target.parent.mkdir(parents=True, exist_ok=True)
    sealed = protect(credentials.model_dump_json().encode(), target.stem.encode())
    handle = NamedTemporaryFile(dir=target.parent, delete=False)
    tmp = Path(handle.name)
    try:
        with handle:
            handle.write(sealed)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def forget(*, upstox=False):
    target = path("Upstox") if upstox else path()
    if target is not None:
        target.unlink(missing_ok=True)
