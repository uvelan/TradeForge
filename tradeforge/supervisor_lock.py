"""Local profile ownership, durable operator intent and process-local readiness."""
import asyncio
import hashlib
import json
import os
import stat
import threading
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

_HELD: ContextVar[tuple[tuple[int, int, asyncio.Task | None], Path | None] | None] = ContextVar(
    "tradeforge_api_owner", default=None
)
_generation = None
_revision = None
_deadline = 0.0


def runtime(root: Path, name: str) -> Path:
    path = root.resolve() / ".runtime" / name
    if path.parent.resolve() != path.parent or path.resolve() != path or path.is_symlink():
        raise RuntimeError("Linked supervisor files are unsupported")
    return path


class Busy(RuntimeError):
    pass


def _regular_stat(info):
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    if (not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_size > 131072
            or (getattr(info, "st_file_attributes", 0) & reparse)):
        raise RuntimeError("Invalid supervisor file")


def _regular(path):
    _regular_stat(path.lstat())


def _open_nofollow(name, flags):
    return os.open(
        name,
        flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
    )


def read_json(root, name):
    path = runtime(root, name)
    _regular(path)
    with path.open("rb") as stream:
        payload = stream.read(131073)
    if len(payload) > 131072:
        raise ValueError("Oversized supervisor file")
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError("Invalid supervisor record")
    return data


def _lock(handle):
    handle.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def occupied(root, name):
    """Probe an existing handle without ever creating a profile or file."""
    path = runtime(root, name + ".lock")
    try:
        _regular(path)
        with path.open("rb") as handle:
            try:
                _lock(handle)
            except OSError:
                return True
    except FileNotFoundError:
        pass
    return False


@contextmanager
def exclusive(root: Path, name: str):
    """Closing the handle releases the lock even on crash. Never unlink a lock file."""
    path = runtime(root, name + ".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        _regular(path)
    except FileNotFoundError:
        pass
    with open(path, "a+b", opener=_open_nofollow) as handle:
        _regular_stat(os.fstat(handle.fileno()))
        try:
            _lock(handle)
        except OSError as exc:
            raise Busy(f"TradeForge {name} lock unavailable for this profile") from exc
        yield


@contextmanager
def api_owner(storage: Path, data_dir: Path | None = None):
    """Permit the mounted research lifespan to reuse its outer API's locks."""
    roots = {storage.resolve()}
    if data_dir is not None:
        roots.add(data_dir.resolve())
    try:
        task = asyncio.current_task()
    except RuntimeError:
        task = None
    owner = (os.getpid(), threading.get_ident(), task)
    held = _HELD.get()
    if held == (owner, storage.resolve()) and data_dir is None:
        token = _HELD.set(None)
        try:
            yield
        finally:
            _HELD.reset(token)
        return
    with ExitStack() as stack:
        for root in sorted(roots):
            stack.enter_context(exclusive(root, "api"))
        token = _HELD.set((owner, data_dir.resolve() if data_dir is not None else None))
        try:
            yield
        finally:
            _HELD.reset(token)


def write_json(root: Path, name: str, payload: dict):
    path = runtime(root, name)
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        with tmp.open("x", encoding="utf-8") as file:
            json.dump(payload, file, allow_nan=False)
            file.flush()
            os.fsync(file.fileno())
        # On Windows a reader may briefly hold the old file without delete sharing.
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if os.name != "nt" or attempt == 4:
                    raise
                sleep(0.02)
        if os.name == "posix":
            descriptor = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
    finally:
        tmp.unlink(missing_ok=True)


@dataclass(frozen=True)
class Intent:
    state: str = "DISABLED"
    port: int = 8000
    revision: str = ""


def _profile(root):
    return hashlib.sha256(os.fsencode(os.path.normcase(str(root.resolve())))).hexdigest()


def read_intent(root: Path) -> Intent:
    try:
        item = read_json(root, "intent.json")
    except FileNotFoundError:
        return Intent()
    except (ValueError, RecursionError):
        raise RuntimeError("Invalid or foreign supervisor intent") from None
    try:
        if (item["profile"] == _profile(root)
                and item["state"] in ("RUNNING", "PAUSED", "STOPPED")
                and type(item["port"]) is int and 1024 <= item["port"] <= 65535
                and isinstance(item["revision"], str) and len(item["revision"]) == 32):
            return Intent(item["state"], item["port"], item["revision"])
    except (KeyError, ValueError, TypeError):
        pass
    raise RuntimeError("Invalid or foreign supervisor intent")


def intent(storage: Path) -> str:
    return read_intent(storage).state


def set_intent(root: Path, state: str, port: int) -> Intent:
    """Caller holds the command lock."""
    if state not in ("RUNNING", "PAUSED", "STOPPED") or not 1024 <= port <= 65535:
        raise ValueError("Invalid supervisor settings")
    desired = Intent(state, port, uuid4().hex)
    write_json(root, "intent.json", dict(asdict(desired), profile=_profile(root)))
    return desired


def arm(generation_id: str, revision: str):
    """Called by the watchdog child before any application import."""
    global _generation, _revision, _deadline
    _generation, _revision, _deadline = generation_id, revision, 0.0


def managed() -> bool:
    return _generation is not None


def generation() -> str | None:
    return _generation


def acknowledge(deadline: float):
    """Absolute monotonic time measured by the parent, including any pipe delay."""
    global _deadline
    _deadline = deadline


def worker_allowed(storage: Path) -> bool:
    """A prerequisite for future managed jobs. Never grants broker permissions."""
    if not managed():
        return True
    try:
        desired = read_intent(storage)
    except (OSError, RuntimeError, ValueError):
        return False
    return desired.state == "RUNNING" and desired.revision == _revision and monotonic() < _deadline
