"""Prospective EURUSD receipts. Only registered, fully elapsed FX days can be scored."""
import asyncio
from datetime import UTC, date, datetime
from hashlib import sha256
import json
import logging
from pathlib import Path
import sys

from fastapi import APIRouter, HTTPException
import numpy as np
from pydantic import BaseModel

from scripts.midnight_monitor import canonical, publish
from scripts.midnight_paper import publication_lock
from .worker_lifecycle import owned_thread
from . import config, crt_forward_quotes as quotes, three_candle_backtest as engine
from .midnight_market import NY, stamp

router = APIRouter(prefix="/api/three-candle-crt/forward")
log = logging.getLogger(__name__)
FEEDS = {"mt5": engine.DEMO, "exness": engine.EXNESS}
OPTIONS = dict(symbol="EURUSD", smt_reference="session", first_hour=7, require_daily=True,
               use_fvg=False, extra_cost_points=5)
RETRY_SECONDS = 1800


def code_digest():
    code = sha256()
    for name in ("crt_ny", "crt_phase7", "crt_sessions", "three_candle_crt", "three_candle_backtest",
                 "crt_forward", "crt_forward_quotes", "midnight_live", "midnight_market"):
        code.update(Path(__file__).with_name(name+".py").read_bytes().replace(b"\r\n", b"\n"))
    for name in ("midnight_archive.py", "midnight_exness.py"):
        code.update((config.ROOT/"scripts"/name).read_bytes().replace(b"\r\n", b"\n"))
    return code.hexdigest()


LOADED_CODE = code_digest()


def policy():
    return dict(**OPTIONS, peer="GBPUSD", timing="intrabar", reward_r=2, spread="recorded bid/ask",
                live_execution=False, feeds=FEEDS, engine=engine.crt_ny.VERSION, code_sha256=LOADED_CODE)


def now():
    return datetime.now(UTC)


def first_day(registered):
    # Registration must predate even the pre-NY range, which starts at 17:00 NY.
    day = registered.astimezone(NY).date() + engine.DAY
    if stamp(day-engine.DAY, 17) <= registered.timestamp():
        day += engine.DAY
    return quotes.weekday(day)


def due(day):
    return datetime.fromtimestamp(stamp(day, 17)+600, UTC)


def score(broker, day, streams):
    inputs, bars = {}, {}
    for key, (symbol, start, end) in quotes.windows(day).items():
        q = streams[key]
        if (q.dtype != np.int64 or q.ndim != 2 or q.shape[1] != 3 or
                (len(q) and (q[0,0] < start*1000 or q[-1,0] >= end*1000 or
                             np.any(np.diff(q[:,0]) < 0) or np.any(q[:,1] <= 0) or np.any(q[:,2] < q[:,1])))):
            raise ValueError("Invalid forward quote window")
        bars[key] = engine.build_bars(q, start, end-start, 3600)
        inputs[key] = dict(symbol=symbol, start=start, end=end, quotes=len(q),
                           sha256=sha256(q.astype("<i8", copy=False).tobytes()).hexdigest(),
                           gap_ms=bars[key][2])
    _, history, prior_gap = bars["prior"]
    previous = engine.crt_phase7.aggregate(history) if prior_gap is None else None
    q, hours, gap = bars["primary"]
    request = engine.NewYorkStudy(broker=broker, start=day, end=day, **OPTIONS)
    case = engine.ny_comparison(day, previous, hours, bars["peer"][1], q, gap, request)["intrabar"]
    engine.deduct_cost([case], request.extra_cost_points)
    return dict(feed=FEEDS[broker], inputs=inputs, case=case)


def root():
    return config.DATA_DIR / "crt-ny-forward"


def registrations():
    return sorted(root().glob("*/registration.json"), reverse=True)


def seal(path, payload):
    checksum = sha256(canonical(payload).encode()).hexdigest()
    publish(path, dict(payload, checksum=checksum))


def read(path):
    doc = json.loads(path.read_bytes())
    checksum = doc.pop("checksum")
    if checksum != sha256(canonical(doc).encode()).hexdigest():
        raise ValueError("Forward receipt checksum mismatch")
    return doc


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def history(path, broker):
    registration = read(path)
    day = first_day(datetime.fromisoformat(registration["registered"]))
    if str(day) != registration["first_day"]:
        raise ValueError("Invalid first FX day")
    previous = digest(path)
    cases = []
    for file in sorted((path.parent/broker).glob("*.json")):
        row = read(file)
        case = row["case"]
        if (file.stem != str(day) or case["session"] != str(day) or row["feed"] != FEEDS[broker]
                or row["previous"] != previous or datetime.fromisoformat(row["recorded"]) < due(day)):
            raise ValueError("Inconsistent prospective session")
        previous = digest(file)
        cases.append(dict(case, inputs=row["inputs"], recorded=row["recorded"], receipt_sha256=previous))
        day = quotes.weekday(day+engine.DAY)
    return day, previous, cases


def pending(path, broker, day):
    file = path.parent/(broker+".pending")
    if file.exists():
        item = json.loads(file.read_bytes())
        if item["day"] == str(day):
            return item
    return None


def stopped(path):
    return path.parent/"STOP.json"


def advance(broker):
    paths = registrations()
    if not paths:
        return False
    path = paths[0]
    if stopped(path).exists() or read(path)["policy"] != policy() or code_digest() != LOADED_CODE:
        return False
    day, previous, _ = history(path, broker)
    if now() < due(day):
        return False
    wait = pending(path, broker, day)
    if wait and now().timestamp() < wait["retry_at"]:
        return False
    try:
        result = score(broker, day, quotes.capture(broker, day))
        error = None
    except quotes.Pending as exc:
        error = str(exc)
    except Exception:
        log.exception("EURUSD paper capture failed for %s on %s", broker, day)
        error = ("Check the connected MetaQuotes-Demo terminal and both symbols." if broker == "mt5"
                 else "Exness Standard archive unavailable or invalid.")
    # No lock across network or terminal calls. A stop or another completed capture wins.
    with publication_lock(root()):
        file = path.parent/broker/f"{day}.json"
        if (stopped(path).exists() or file.exists() or read(path)["policy"] != policy()
                or code_digest() != LOADED_CODE or now() < due(day)):
            return False
        if error:
            temp = path.parent/(broker+".tmp")
            temp.write_text(json.dumps(dict(day=str(day), reason=error, retry_at=now().timestamp()+RETRY_SECONDS)))
            temp.replace(path.parent/(broker+".pending"))
            return False
        seal(file, dict(**result, previous=previous, recorded=now().isoformat()))
        return True


async def monitor(stop, broker):
    while not stop.is_set():
        delay = 60
        try:
            if await owned_thread(advance, broker):
                delay = 5
        except Exception:
            log.exception("EURUSD forward ledger unavailable for %s", broker)
        try:
            await asyncio.wait_for(stop.wait(), delay)
        except TimeoutError:
            pass


async def supervise(stop):
    if sys.modules.get("MetaTrader5", True) is None:
        return  # The offline launcher disables external captures.
    await asyncio.gather(*(monitor(stop, broker) for broker in FEEDS))


def snapshot(run=None):
    paths = registrations()
    ids = [p.parent.name for p in paths]
    if run is not None and run not in ids:
        raise HTTPException(404, "Unknown forward test")
    if not paths:
        return dict(runs=[], first_day=str(first_day(now())), policy=policy())
    path = paths[ids.index(run) if run else 0]
    doc = read(path)
    stop = read(stopped(path))["stopped"] if stopped(path).exists() else None
    feeds = {}
    for broker in FEEDS:
        day, _, cases = history(path, broker)
        feeds[broker] = dict(next_day=str(day), due=due(day).isoformat(), pending=pending(path, broker, day),
                             cases=cases, summary=engine.summarize(cases))
    return dict(**doc, runs=ids, run=path.parent.name, stopped=stop, feeds=feeds,
                policy_changed=policy()!=doc["policy"] or code_digest()!=LOADED_CODE,
                registration_sha256=digest(path))


@router.get("")
def status(run: str | None = None):
    try:
        return snapshot(run)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise HTTPException(409, "Cannot verify the EURUSD forward receipts.") from exc


class Start(BaseModel, extra="forbid"):
    pass


class Stop(Start):
    run: str


@router.post("/start")
def start(request: Start):
    if code_digest() != LOADED_CODE:
        raise HTTPException(409, "Restart the backend to use the updated forward rules.")
    folder = root()
    folder.mkdir(exist_ok=True, parents=True)
    with publication_lock(folder):
        paths = registrations()
        if paths and not stopped(paths[0]).exists():
            raise HTTPException(409, "A forward test is already registered.")
        at = now()
        run = at.strftime("%Y%m%dT%H%M%S%fZ")
        if paths and run <= paths[0].parent.name:
            raise HTTPException(409, "Check the local clock before starting a new test.")
        seal(folder/run/"registration.json", dict(registered=at.isoformat(),
             first_day=str(first_day(at)), policy=policy()))
    return status(run)


@router.post("/stop")
def stop_run(request: Stop):
    if not root().is_dir():
        raise HTTPException(409, "No registered forward test.")
    with publication_lock(root()):
        paths = registrations()
        if not paths or paths[0].parent.name != request.run:
            raise HTTPException(409, "Refresh the current test before stopping it.")
        if not stopped(paths[0]).exists():
            seal(stopped(paths[0]), dict(stopped=now().isoformat()))
    return status(request.run)
