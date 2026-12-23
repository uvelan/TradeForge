"""One bounded terminal read for the rolling recorder. No legacy recorder ownership."""
import asyncio
from decimal import Decimal
import json
from math import nextafter
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
from uuid import uuid4

from tradeforge import service_health, supervisor_lock
from tradeforge.market import MT5_LOCK
from .. import recording_source, recording_worker, tick_history
from .contracts import digest


def enabled():
    if supervisor_lock.managed() or sys.modules.get("MetaTrader5", ...) is None:
        raise tick_history.TickIntegrityError("MT5_DISABLED")
    if os.name != "nt" or service_health.host_metrics(Path(__file__).parent)["desktop"] is not True:
        raise tick_history.TickIntegrityError("INTERACTIVE_REQUIRED")


def verify(mt5, items, expected):
    """Verify aliases and lot conventions against the same live terminal as the tick read."""
    feed = recording_source._feed(mt5)[1]
    if expected is not None and expected != digest(["MT5", feed]):
        raise recording_source.FeedChanged
    for item in items:
        alias, symbol = item["provider_symbol"], item["symbol"]
        info = mt5.symbol_info(alias)
        if (not info or info.name != alias or info.currency_base != symbol[:3] or info.currency_profit != symbol[3:]
                or Decimal(str(info.trade_tick_size)) * item["scale"] != item["tick_size"]
                or Decimal(str(info.trade_contract_size)) != item["lot_size"]
                or Decimal(str(info.volume_step)) * item["lot_size"] != item["quantity_step"]):
            raise tick_history.TickIntegrityError("UNVERIFIED_MAPPING")


def _price(value, scale):
    # MT5 doubles can be one representable step either side of a decimal
    # quote. Leave all other values intact for the strict grid checks.
    if not 0 < value <= 10**12 / scale:
        return value
    grid = round(value * scale) / scale
    return grid if grid > 0 and nextafter(value, grid) == grid else value


def _serve(folder):
    Thread(target=recording_worker._watch_parent, daemon=True).start()
    req = json.loads((folder / "request").read_bytes())
    response = {k: req[k] for k in ("owner", "request", "mode")}
    checked = False

    def check():
        nonlocal checked
        if monotonic() >= req["deadline"]:
            raise TimeoutError
        if not checked:
            verify(sys.modules["MetaTrader5"], req["items"], req["expected"])
            checked = True

    try:
        enabled()
        scales = {item["provider_symbol"]: item["scale"] for item in req["items"]}
        aliases = list(scales)
        feed, ticks = tick_history.read_ticks(aliases, req["start"], req["end"], req["feed"], check=check)
        response.update(feed=feed, returned=ticks.returned, rows=[
            [t.symbol, t.market_utc_ms, t.broker_ms, t.received_utc_ms, t.ordinal,
             _price(t.bid, scales[t.symbol]), _price(t.ask, scales[t.symbol]),
             _price(t.last, scales[t.symbol]), t.volume, t.volume_real, t.flags] for t in ticks])
    except recording_source.FeedChanged:
        response.update(error="FEED_CHANGED")
    except tick_history.TickIntegrityError as exc:
        response.update(error=str(exc), count=getattr(exc, "count", 0))
    except TimeoutError:
        response.update(error="SOURCE_TIMEOUT")
    except (AttributeError, ArithmeticError, TypeError, ValueError):
        response.update(error="UNVERIFIED_MAPPING")
    except (RuntimeError, OSError, ImportError):
        response.update(error="SOURCE_UNAVAILABLE")
    body = json.dumps(response, allow_nan=False, separators=(",", ":")).encode()
    if len(body) > recording_worker.MAX_BYTES:
        raise RuntimeError("Recorder response limit")
    (folder / "response").write_bytes(body)


def _launch(folder):
    executable = sys.executable
    env = None
    if os.name == "nt" and sys.prefix != sys.base_prefix:
        # Supervise the interpreter itself instead of a Windows venv launcher.
        executable = sys._base_executable
        env = dict(os.environ, __PYVENV_LAUNCHER__=sys.executable)
    return subprocess.Popen(
        [executable, "-B", "-m", "research_backend.app.markets.stream_ticks", str(folder)],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


async def read(items, start, end, feed, expected, *, after_wait=None):
    enabled()
    deadline = monotonic() + recording_worker.TIMEOUT
    wait_until = monotonic() + 3
    waited = False
    while not MT5_LOCK.acquire(blocking=False):
        waited = True
        if monotonic() >= wait_until:
            raise TimeoutError
        await asyncio.sleep(.01)
    try:
        if waited:
            if after_wait is not None:
                await after_wait()
            enabled()
            if monotonic() >= deadline:
                raise TimeoutError
        with TemporaryDirectory(prefix="tradeforge-stream-") as tmp:
            folder = Path(tmp)
            fields = ("symbol", "provider_symbol", "scale", "tick_size", "lot_size", "quantity_step")
            req = dict(mode="ticks", request=uuid4().hex, owner=uuid4().hex, deadline=deadline,
                       start=start, end=end, feed=feed, expected=expected,
                       items=[{k: item[k] for k in fields} for item in items])
            (folder / "request").write_text(json.dumps(req), encoding="utf8")
            proc = _launch(folder)
            MT5_LOCK.supervise(proc)
            try:
                while proc.poll() is None:
                    if monotonic() >= deadline:
                        raise TimeoutError
                    await asyncio.sleep(.01)
                if proc.returncode:
                    raise RuntimeError("Recorder worker exited")
            finally:
                try:
                    if proc.poll() is None:
                        proc.kill()
                finally:
                    proc.stdin.close()
                    proc.wait(timeout=2)
            with (folder / "response").open("rb") as stream:
                data = stream.read(recording_worker.MAX_BYTES + 1)
    finally:
        MT5_LOCK.release()
    return await asyncio.wait_for(asyncio.to_thread(recording_worker._decode, data, req), deadline-monotonic())


if __name__ == "__main__":
    if os.name == "nt":
        # On Windows, NumPy's native loader can block behind the watchdog's
        # stdin read. Load MT5's dependency before starting that thread.
        import numpy  # noqa: F401

    _serve(Path(sys.argv[1]))
