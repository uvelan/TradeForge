"""One bounded MT5 recording request per disposable Python interpreter.

The API owns the shared terminal lock for the entire child lifetime. Files
avoid blocking a pipe on a large response. A child never imports the API.
"""
import asyncio
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from uuid import uuid4

from tradeforge.market import MT5_LOCK
from . import recording_source, tick_history

TIMEOUT = 12
MAX_BYTES = 24 * 1024 * 1024
READERS = {"ticks": tick_history.read_ticks, "samples": recording_source.read_quotes}


def _watch_parent():
    # stdin has exactly one writer (the API). EOF also covers an abrupt exit.
    try:
        os.read(0, 1)
    finally:
        os._exit(1)


def _serve(directory):
    threading.Thread(target=_watch_parent, daemon=True).start()
    req = json.loads((directory / "request").read_bytes())
    mode = req["mode"]
    response = {"owner": req["owner"], "request": req["request"], "mode": mode}

    # The parent already serializes access. Recheck persisted ownership too:
    # another API can stop or expire this run between symbol reads.
    if req.get("postgres"):
        from tradeforge.postgres import open_pg
        conn = open_pg("research", "reader")
    else:
        conn = sqlite3.connect(req["database"], uri=True, timeout=.25)

    def check():
        row = conn.execute("SELECT heartbeat_ms FROM quote_recordings WHERE id=" +
                           ("%s" if req.get("postgres") else "?") + " AND state='RUNNING'",
                           (req["owner"],)).fetchone()
        if not row or time.time_ns()//1_000_000 - row[0] >= req["lease_ms"]:
            raise RuntimeError("Inactive recorder")
        if time.monotonic() >= req["deadline"]:
            raise TimeoutError

    try:
        check()
        feed, rows = READERS[mode](*req["args"], check=check)
        if mode == "ticks":
            response["returned"] = rows.returned
            rows = [[t.symbol, t.market_utc_ms, t.broker_ms, t.received_utc_ms, t.ordinal,
                     t.bid, t.ask, t.last, t.volume, t.volume_real, t.flags] for t in rows]
        response.update(feed=feed, rows=rows)
    except recording_source.FeedChanged:
        response.update(error="FEED_CHANGED")
    except tick_history.TickIntegrityError as exc:
        response.update(error=str(exc), count=getattr(exc, "count", 0))
    except TimeoutError:
        response.update(error="SOURCE_TIMEOUT")
    except (RuntimeError, OSError, ImportError):
        response.update(error="SOURCE_UNAVAILABLE")
    finally:
        conn.close()
    data = json.dumps(response, allow_nan=False, separators=(",", ":")).encode()
    if len(data) > MAX_BYTES:
        raise ValueError("Recorder response limit")
    (directory / "response").write_bytes(data)


def _decode(payload, req):
    if len(payload) > MAX_BYTES:
        raise RuntimeError("Recorder response limit")
    try:
        result = json.loads(payload)
        if any(result[k] != req[k] for k in ("owner", "request", "mode")):
            raise RuntimeError("Unexpected recorder response")
        error = result.get("error")
        if error == "SOURCE_TIMEOUT":
            raise TimeoutError
        if error == "SOURCE_UNAVAILABLE":
            raise RuntimeError("MT5 unavailable")
        if error == "FEED_CHANGED":
            raise recording_source.FeedChanged
        if error == "REQUEST_LIMIT":
            raise tick_history.RequestLimit(result["count"])
        if error:
            raise tick_history.TickIntegrityError(error)
        rows = result["rows"]
        if req["mode"] == "ticks":
            if not len(rows) <= result["returned"] <= tick_history.MAX_TICKS:
                raise RuntimeError("Recorder row limit")
            rows = tick_history.TickBatch((tick_history.Tick(*row) for row in rows), result["returned"])
        elif len(rows) != len(req["args"][0]):
            raise RuntimeError("Incomplete quote response")
        return result["feed"], rows
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Invalid recorder response") from exc


def _launch(tmp):
    executable = sys.executable
    env = None
    if os.name == "nt" and sys.prefix != sys.base_prefix:
        # Windows venv python.exe is a launcher. Supervise the actual interpreter
        # so kill/wait cannot leave its native MT5 call running in a grandchild.
        executable = sys._base_executable
        env = dict(os.environ, __PYVENV_LAUNCHER__=sys.executable)
    return subprocess.Popen(
        [executable, "-m", "research_backend.app.recording_worker", tmp],
        env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


async def _isolated(owner, mode, args):
    from . import db
    from .recording_lease import LEASE_MS

    deadline = time.monotonic() + TIMEOUT
    lock_deadline = min(deadline, time.monotonic()+3)
    while not MT5_LOCK.acquire(blocking=False):
        if time.monotonic() >= lock_deadline:
            raise RuntimeError("MT5 busy")
        await asyncio.sleep(.01)
    try:
        with TemporaryDirectory(prefix="tradeforge-recorder-") as tmp:
            directory = Path(tmp)
            from tradeforge.postgres import active
            req = dict(postgres=active(db.DATABASE, "research"), owner=owner, request=uuid4().hex, mode=mode, args=args, deadline=deadline,
                       database=db.DATABASE.resolve().as_uri()+"?mode=ro", lease_ms=LEASE_MS)
            (directory / "request").write_text(json.dumps(req), encoding="utf8")
            proc = _launch(tmp)
            MT5_LOCK.supervise(proc)
            try:
                while proc.poll() is None:
                    if time.monotonic() >= deadline:
                        raise TimeoutError
                    await asyncio.sleep(.01)
                if time.monotonic() >= deadline:
                    raise TimeoutError
                if proc.returncode:
                    raise RuntimeError("Recorder worker exited")
            finally:
                try:
                    if proc.poll() is None:
                        proc.kill()
                finally:
                    proc.stdin.close()
                    proc.wait(timeout=2)
            # Read while the directory is owned, parse off the event loop.
            with (directory / "response").open("rb") as f:
                payload = f.read(MAX_BYTES + 1)
    finally:
        MT5_LOCK.release()
    return await asyncio.wait_for(asyncio.to_thread(_decode, payload, req), deadline-time.monotonic())


def current_reader(mode):
    return tick_history.read_ticks if mode == "ticks" else recording_source.read_quotes


async def request(owner, mode, *args):
    reader = current_reader(mode)
    if reader is not READERS[mode]:
        # Explicitly injected, non-terminal fixtures run in the test process.
        return await asyncio.wait_for(asyncio.to_thread(reader, *args), timeout=TIMEOUT)
    if sys.modules.get("MetaTrader5", ...) is None:
        raise RuntimeError("MT5 bridge disabled")
    return await _isolated(owner, mode, args)


if __name__ == "__main__":
    _serve(Path(sys.argv[1]))
