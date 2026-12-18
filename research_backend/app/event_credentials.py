"""Local Windows user protection for the optional Telegram recipient."""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import stat
from tempfile import NamedTemporaryFile

from tradeforge import supervisor_lock

from . import db
from .markets import kite_store

DISABLED = b"TradeForge.Telegram.Disabled.v1\n"
EMPTY = "0" * 64
MAX_BYTES = 8192


class Conflict(RuntimeError):
    pass


@dataclass(frozen=True, repr=False)
class Recipient:
    bot_token: str
    chat_id: str
    binding: str

    def __post_init__(self):
        if not (isinstance(self.bot_token, str)
                and re.fullmatch(r"[1-9][0-9]{4,15}:[A-Za-z0-9_-]{30,80}", self.bot_token)
                and isinstance(self.chat_id, str) and re.fullmatch("[1-9][0-9]{0,15}", self.chat_id)
                and int(self.chat_id) < 2**52 and isinstance(self.binding, str)
                and re.fullmatch("[a-f0-9]{64}", self.binding)):
            raise ValueError("Check the bot token and positive private chat ID")


def path():
    if os.name != "nt" or not os.environ.get("LOCALAPPDATA"):
        return None
    folder = Path(os.environ["LOCALAPPDATA"])
    if not folder.is_absolute():
        return None
    profile = os.path.normcase(str(Path(db.DATABASE).resolve()))
    name = sha256(("telegram-v1:" + profile).encode()).hexdigest()
    return folder / "TradeForge" / "Telegram" / (name + ".bin")


def exclusive():
    # Shared with dispatch, including its last consent check and bounded request.
    return supervisor_lock.exclusive(Path(db.DATABASE).parent, "telegram")


def _read(target):
    if target.resolve() != target or target.is_symlink():
        raise OSError("Linked recipient storage")
    try:
        info = target.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
        raise OSError("Unsafe recipient storage")
    with target.open("rb") as handle:
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise OSError("Invalid recipient storage")
    return data


def _open(target, data):
    if data is None or (data.startswith(DISABLED) and len(data) == len(DISABLED) + 32):
        return None
    plain = kite_store.protect(data, target.stem.encode("ascii"), decrypt=True)
    return Recipient(**json.loads(plain))


def load():
    target = path()
    return _open(target, _read(target)) if target else None


@lru_cache(maxsize=1)
def _pin(target, data):
    # Never cache cleartext credentials or take the dispatch lock inside a DB
    # transaction. The worker independently reopens the blob before every send.
    recipient = _open(target, data)
    return recipient.binding if recipient else None


def binding():
    try:
        target = path()
        return _pin(target, _read(target)) if target else None
    except (OSError, ValueError, TypeError, RuntimeError):
        return None


def _revision(data):
    return sha256(data).hexdigest() if data is not None else EMPTY


def status():
    result = dict(supported=True, enabled=False, state="LOCKED", channel="TELEGRAM", revision=EMPTY)
    try:
        target = path()
        if target is None:
            return dict(result, supported=False, state="UNSUPPORTED")
        data = _read(target)
        result["revision"] = _revision(data)
        enabled = _open(target, data) is not None
        return dict(result, enabled=enabled, state="READY" if enabled else "DISABLED")
    except (OSError, ValueError, TypeError, RuntimeError):
        return result


def change(revision, recipient=None):
    """Caller holds exclusive(). Never publish a plaintext file, even temporarily."""
    target = path()
    if target is None:
        raise OSError("Windows user protection unavailable")
    if revision != _revision(_read(target)):
        raise Conflict
    if recipient is None:
        # Destroy the old blob and retain only a random revision. An editor
        # opened before a save/forget cycle cannot silently reinstall a token.
        data = DISABLED + secrets.token_bytes(32)
    else:
        plain = json.dumps(vars(recipient), separators=(",", ":")).encode()
        data = kite_store.protect(plain, target.stem.encode("ascii"))
        if not data or len(data) > MAX_BYTES or _open(target, data) != recipient:
            raise OSError("Cannot verify protected recipient")
    target.parent.mkdir(parents=True, exist_ok=True)
    handle = NamedTemporaryFile(dir=target.parent, delete=False)
    temp = Path(handle.name)
    try:
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    _pin.cache_clear()
    return status()
