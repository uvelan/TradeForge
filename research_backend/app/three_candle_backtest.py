"""Bounded, read-only three-candle CRT replay of local quote archives."""
from datetime import date, timedelta
from hashlib import sha256
import json
from threading import Lock
from typing import Literal

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictBool, model_validator

from . import crt_confluence as phase3, crt_entries, crt_peers, crt_phase7, crt_ny, crt_ranges, crt_review, crt_sessions
from .config import STORAGE_ROOT
from .midnight_history import DEMO, EXNESS, comparison_feed
from .midnight_market import Bar, group_minutes, stamp
from .three_candle_crt import (
    DAILY_OPEN_MS, EXIT_LEAD, FRAMES, KEY_HISTORY, MAX_GAP_MS, VERSION, setup, simulate, summarize,
)

router = APIRouter(prefix="/api/three-candle-crt")
ARCHIVE = STORAGE_ROOT / "midnight-history"
RUNNING = Lock()
DAY = timedelta(days=1)
WARMUP = 40


class InsufficientCoverage(ValueError):
    """No point in the selected days has enough prior data for this model."""


class SessionStudy(BaseModel, extra="forbid"):
    broker: Literal["mt5", "exness"] = "mt5"
    symbol: Literal["GBPUSD", "AUDUSD", "EURUSD", "NZDUSD"]
    start: date
    end: date

    @model_validator(mode="after")
    def date_bounds(self):
        if self.end < self.start or (self.end.year, self.end.month, self.end.day) >= (
                self.start.year+5, self.start.month, self.start.day):
            raise ValueError("Select up to five years in chronological order")
        return self


class CostStudy(SessionStudy):
    extra_cost_points: int = Field(default=0, strict=True, ge=0, le=1000)


class NewYorkStudy(CostStudy):
    require_daily: StrictBool = False
    use_fvg: StrictBool = True
    first_hour: Literal[6, 7] = 6
    smt_reference: Literal["hourly", "session"] = "hourly"

    @model_validator(mode="after")
    def session_reference(self):
        if self.smt_reference == "session" and self.first_hour < 7:
            raise ValueError("Session SMT needs a completed hour from 07:00 New York")
        return self


class Study(CostStudy):
    phase2: StrictBool = False
    phase3: StrictBool = False
    expanded: StrictBool = False
    child_frame: Literal["M1", "M3", "M5"] | None = None
    frames: Literal["D1/H1", "H4/M15"]

    @model_validator(mode="after")
    def bounds(self):
        if self.expanded and not self.phase3:
            raise ValueError("The integrated comparison requires Phases 2 and 3")
        if self.phase3 and not self.phase2:
            raise ValueError("Phase 3 requires Phase 2 for the matched entry comparison")
        if self.child_frame and (not self.phase3 or
                                 (self.frames == "D1/H1") != (self.child_frame == "M5")):
            raise ValueError("Phase 3 supports H4/M15 with M1 or M3, and D1/H1 with M5")
        return self


def archive(root, symbol, feed, *, optional=False):
    raw = (root / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    if (comparison_feed(manifest) != feed or manifest["basis"] != "bid/ask integer 1e-5"
            or (feed == DEMO and manifest["broker_clock"] != "Europe/Helsinki")):
        raise ValueError("Unexpected archive feed, clock or price units")
    days = {}
    for part in manifest["partitions"]:
        if part["symbol"] == symbol:
            day = date.fromisoformat(part["day"])
            if day in days or ("error" not in part and part.get("file") != f"{symbol}-{day}.parquet"):
                raise ValueError("Invalid daily quote reference")
            days[day] = None if "error" in part else part
    if not days and not optional:
        raise ValueError("No quote history for the selected pair")
    return days, sha256(raw).hexdigest()


def read_ticks(root, day, part):
    if part is None:
        return np.empty((0, 3), dtype=np.int64)
    raw = (root / part["file"]).read_bytes()
    if sha256(raw).hexdigest() != part["sha256"]:
        raise ValueError(f"Quote checksum mismatch on {day}")
    table = pq.read_table(pa.BufferReader(raw), columns=["ms", "bid", "ask"])
    if (table.num_rows != part["rows"] or any(col.null_count or col.type != pa.int64()
                                              for col in table.columns)):
        raise ValueError(f"Invalid daily quote table on {day}")
    ticks = np.column_stack([col.to_numpy() for col in table.columns])
    ms, bid, ask = ticks.T
    midnight = (day-date(1970, 1, 1)).days * 86400000
    if (len(ms) and (ms[0] < midnight or ms[-1] >= midnight+86400000
                     or np.any(ms[1:] < ms[:-1]) or np.any(bid <= 0) or np.any(ask < bid))):
        raise ValueError(f"Invalid bid/ask stream on {day}")
    return ticks


def sessions(root, days, start, end, warmup=WARMUP):
    """FX days named by the date of their 17:00 New York close."""
    day = max(min(days)+DAY, start-timedelta(days=warmup))
    last_day = previous = None
    while day <= end:
        if day.weekday() < 5:
            if last_day != day-DAY:
                previous = read_ticks(root, day-DAY, days.get(day-DAY))
            current = read_ticks(root, day, days.get(day))
            a, b = stamp(day-DAY, 17), stamp(day, 17)
            left = previous[:, 0].searchsorted(a*1000)
            right = current[:, 0].searchsorted(b*1000)
            yield day, a, np.concatenate((previous[left:], current[:right]))
            last_day, previous = day, current
        day += DAY


def build_bars(q, t, duration, step):
    """Allow a delayed daily open only for H1 and coarser daily history."""
    ms = q[:, 0]
    end = (t+duration)*1000
    opening_limit = DAILY_OPEN_MS if duration == 86400 and step >= 3600 else MAX_GAP_MS
    delays = np.diff(ms, prepend=t*1000, append=end)
    interrupted = delays > MAX_GAP_MS
    interrupted[0] = delays[0] > opening_limit
    gaps = np.flatnonzero(interrupted)
    gap_at = None
    if len(gaps):
        k = gaps[0]
        if k:
            gap_at = int(ms[k-1]) + MAX_GAP_MS
        else:
            gap_at = t*1000 + opening_limit
        q = q[:k]
    bars = []
    ends = q[:, 0].searchsorted(np.arange(t, t+duration+step, step)*1000)
    for i, (left, right) in enumerate(zip(ends, ends[1:])):
        at = t+i*step
        if gap_at is not None and (at+step)*1000 > gap_at:
            break
        prices = q[left:right, 1]
        if not len(prices):
            # A missing M3 bar can fit inside the five-minute quote tolerance.
            gap_at = (at+step)*1000
            q = q[:right]
            break
        bars.append(Bar(at, int(prices[0]), int(prices.max()), int(prices.min()),
                        int(prices[-1]), len(prices)))
    return q, bars, gap_at


def source(request):
    """Combine verified same-feed partitions, newest capture last."""
    extended = ARCHIVE.parent / "crt-five-year"
    if request.broker == "mt5":
        feed = DEMO
        roots = [ARCHIVE, ARCHIVE.parent / "crt-extra-history", extended / "mt-extra"]
    else:
        feed = EXNESS
        roots = [ARCHIVE / "exness", extended / "ex-extra"]
    days, hashes = {}, []
    for root in roots:
        if not (root / "manifest.json").is_file():
            continue
        parts, digest = archive(root, request.symbol, feed, optional=True)
        if not parts:
            continue
        hashes.append(digest)
        for day, part in parts.items():
            # Only use a path constructed here, after archive validated the basename.
            days[day] = None if part is None else dict(part, file=root.relative_to(ARCHIVE.parent) / part["file"])
    if not days:
        raise ValueError("No verified quote archive for the selected pair and feed")
    if request.start <= min(days) or request.end > max(days):
        raise ValueError(f"Available FX dates are {min(days)+DAY} through {max(days)}")
    # Supplemental captures can span both ends of a study while omitting
    # years in the middle. An explicit failed partition is still a known gap.
    for offset in range((request.end-request.start).days+1):
        session = request.start + offset*DAY
        if session.weekday() < 5:
            for utc_day in (session-DAY, session):
                if utc_day not in days:
                    raise InsufficientCoverage(f"Missing {request.symbol} archive date {utc_day} UTC")
    digest = hashes[0] if len(hashes) == 1 else sha256("".join(hashes).encode()).hexdigest()
    return ARCHIVE.parent, feed, days, digest


def deduct_cost(cases, points):
    """Charge a fixed round-trip allowance once per close, independent of stop distance."""
    for case in cases:
        if "r" in case and "gross_points" not in case:
            net = case["points"] - points
            case.update(gross_points=case["points"], points=net, r=net / case["risk_points"])


def ny_five(stream, day, lookback):
    opening, end = crt_sessions.bounds(day, "NY AM")
    start = opening-lookback*3600
    a, b = stream[:,0].searchsorted([start*1000, end*1000])
    return build_bars(stream[a:b], start, end-start, 300)[1]


def ny_comparison(day, previous, hours, other_hours, q, gap, request):
    """Common signal and executable-tick path for historical and prospective FX days."""
    return crt_ny.attempt(day, previous, hours, other_hours, ny_five(q, day, 2), q, gap, request)


def ny_backtest(request):
    """Replay the original session rules and optional timing comparisons on one quote pass."""
    compare = isinstance(request, NewYorkStudy)
    root, feed, days, digest = source(request)
    peer = crt_peers.PEERS[request.symbol]
    peer_root, peer_feed, peer_days, peer_digest = source(request.model_copy(update={"symbol":peer}))
    if peer_feed != feed:
        raise ValueError("New York replay requires the same feed for both instruments")
    primary = sessions(root, days, request.start, request.end, 7)
    comparison = sessions(peer_root, peer_days, request.start, request.end, 0)
    previous = None
    models = {"reference": []}
    if compare:
        models.update({name: [] for name in crt_ny.MODES})
    counts = [0, 0]
    for day, t, raw in primary:
        q, hours, gap = build_bars(raw, t, 86400, 3600)
        if day >= request.start:
            paired = next(comparison, None)
            if paired is None or paired[:2] != (day, t):
                raise InsufficientCoverage(f"Missing matching {peer} FX session for {day}")
            other = paired[2]
            counts[0] += len(raw)
            counts[1] += len(other)
            peer_q, other_hours, _ = build_bars(other, t, 86400, 3600)
            models["reference"].append(crt_phase7.attempt(
                day, previous, hours, other_hours, ny_five(q, day, 1), ny_five(peer_q, day, 1), q, gap))
            if compare:
                result = ny_comparison(day, previous, hours, other_hours, q, gap, request)
                for mode, case in result.items():
                    models[mode].append(case)
        previous = crt_phase7.aggregate(hours) if gap is None else None
    selected = crt_ny.MODES if compare else ("reference",)
    if not any("armed" in c or c["status"] not in ("data_gap", "missing_previous_day")
               for name in selected for c in models[name]):
        raise InsufficientCoverage("Insufficient paired history for New York replay")
    rows = {}
    for mode, cases in models.items():
        if request.extra_cost_points:
            deduct_cost(cases, request.extra_cost_points)
        rows[mode] = dict(cases=cases, summary=summarize(cases))
    identity = dict(feed=feed, peer=peer, manifest_sha256=digest, peer_manifest_sha256=peer_digest,
                    coverage=dict(quotes=counts[0], peer_quotes=counts[1], sessions=len(models["reference"])))
    policy = dict(timezone="America/New_York", entry_hours=[7,11], reward_r=2,
                  stop_buffer_points=1, max_gap_ms=MAX_GAP_MS, daily_open_ms=DAILY_OPEN_MS,
                  exit_lead_seconds=EXIT_LEAD, spread="archived bid/ask",
                  extra_cost_points=request.extra_cost_points)
    response = dict(**identity, version=crt_phase7.VERSION, policy=policy,
                    request=request.model_dump(mode="json", include=set(CostStudy.model_fields)),
                    **rows.pop("reference"))
    if not compare:
        return response
    policy = dict(policy, first_raid_hour=request.first_hour,
                  smt_reference=request.smt_reference, hourly_lookback=crt_ny.LOOKBACK,
                  require_daily=request.require_daily, use_fvg=request.use_fvg)
    return dict(**identity, version=crt_ny.VERSION, request=request.model_dump(mode="json"),
                policy=policy, variants=rows, reference=response)


def phase7_backtest(request):
    """Compatibility entry point for existing historical studies."""
    return ny_backtest(request)


def session_backtest(request):
    root, feed, days, digest = source(request)
    groups = {}
    for day, _, daily in sessions(root, days, request.start, request.end, 0):
        if day < request.start:
            continue
        minutes = group_minutes(*daily[:, :2].T)
        for clock, model, mode, attempt in crt_sessions.studies(minutes, daily, day):
            groups.setdefault((clock, model, mode), []).append(attempt)
    if not groups:
        raise InsufficientCoverage("No FX weekdays selected")
    if all(c["status"] in ("missing_reference", "data_gap") and "sweep" not in c
           for cases in groups.values() for c in cases):
        raise InsufficientCoverage("No session has sufficient minute history for these dates")
    return dict(version=crt_sessions.VERSION, feed=feed, manifest_sha256=digest,
                request=request.model_dump(mode="json", include={"broker", "symbol", "start", "end"}),
                timezone="America/New_York", clocks=crt_sessions.CLOCKS,
                studies=[dict(clock=clock, model=model, mode=mode, summary=summarize(cases), cases=cases)
                         for (clock, model, mode), cases in groups.items()])


def backtest(request):
    root, feed, days, digest = source(request)
    duration, step = FRAMES[request.frames]
    results = {"MSS": [], "CISD": []}
    entries = {mode: {kind: [] for kind in crt_entries.KINDS} for mode in results}
    if request.phase3:
        peers = crt_peers.load(ARCHIVE.parent / "crt-peers", feed, request.symbol, step,
                               start=stamp(request.start-DAY, 17), end=stamp(request.end, 17))
        fine = 60 if request.child_frame == "M1" else phase3.CHILD[request.frames]
        names = ["MTF", "NESTED"] + (["SMT", "BOTH"] if peers[0]["available"] else [])
        studies = {name: {mode: {kind: [] for kind in phase3.KINDS} for mode in results}
                   for name in names}
        previous_quotes = None
    high, low = [], []
    slots = gaps = quotes = ready = 0
    ranges = crt_ranges.Comparisons() if request.expanded else None
    warmup = crt_ranges.WARMUP if ranges else WARMUP
    for day, opening, daily in sessions(root, days, request.start, request.end, warmup):
        if ranges:
            _, complete, interrupted = build_bars(daily, opening, 86400, 86400)
            ranges.days.append((opening, complete[0] if interrupted is None else None))
            if day < request.start-timedelta(days=WARMUP):
                continue
        measured = day >= request.start
        if measured:
            quotes += len(daily)
        boundaries = daily[:, 0].searchsorted(np.arange(opening, opening+86400+duration, duration)*1000)
        for i, (left, right) in enumerate(zip(boundaries, boundaries[1:])):
            t = opening+i*duration
            q, bars, gap_at = build_bars(daily[left:right], t, duration, step)
            if measured:
                slots += 1
                ready += int(len(high) >= 5)
                pattern = setup(high)
                if pattern:
                    steps = child = None
                    for mode, cases in results.items():
                        case = simulate(pattern, low, bars, q, t, duration, step, mode, gap_at)
                        cases.append(dict(session=str(day), **case))
                        if request.phase2:
                            if steps is None and "confirmed" in case:
                                steps = list(crt_entries.zone_steps(low, bars, t, step))
                            variants = crt_entries.compare(cases[-1], steps, q, duration, step, gap_at)
                            for kind, variant in variants.items():
                                entries[mode][kind].append(variant)
                            if request.phase3:
                                if child is None and "confirmed" in case:
                                    before = []
                                    if high[-1].t+duration == t:
                                        _, before, interrupted = build_bars(previous_quotes, t-duration, duration, fine)
                                        if interrupted is not None:
                                            before = []
                                    _, small, cutoff = build_bars(daily[left:right], t, duration, fine)
                                    # Child gaps stop signals and new fills. The parent
                                    # stream is already truncated at any real quote outage.
                                    child = (before[-64:], small, q, fine, cutoff)
                                study = phase3.compare(pattern, high, low, bars, duration, step, mode,
                                                       cases[-1], variants, child, peers)
                                if ranges:
                                    ranges.add(mode, cases[-1], variants["FVG"], study, child,
                                               bars, step, q, duration, gap_at)
                                for name, group in study.items():
                                    for kind, attempt in group.items():
                                        studies[name][mode][kind].append(attempt)
            if gap_at is not None:
                gaps += int(measured)
                high.clear()
                low.clear()
                continue
            high.append(Bar(t, bars[0].o, max(b.h for b in bars), min(b.l for b in bars),
                            bars[-1].c, len(q)))
            high = high[-(KEY_HISTORY+2):]
            low = (low+bars)[-64:]
            if request.phase3:
                previous_quotes = q
    if not slots or not ready or gaps == slots:
        raise InsufficientCoverage("Insufficient contiguous quote history for these dates")
    if request.extra_cost_points:
        # Apply after signal and fill generation, before any paired statistics.
        groups = [entries, *(studies.values() if request.phase3 else [])]
        if ranges:
            groups.append(ranges.rows)
        for cases in results.values():
            deduct_cost(cases, request.extra_cost_points)
        for group in groups:
            for variants in group.values():
                for cases in variants.values():
                    deduct_cost(cases, request.extra_cost_points)
    response = dict(version=VERSION, request=request.model_dump(mode="json", exclude={"phase2","phase3","child_frame","expanded"}), feed=feed,
                manifest_sha256=digest, scale=100000, session_close="17:00 America/New_York",
                coverage=dict(slots=slots, gaps=gaps, history_ready=ready, quotes=quotes),
                policy=dict(key_history=KEY_HISTORY, warmup_days=WARMUP, max_gap_ms=MAX_GAP_MS,
                            daily_open_tolerance_ms=DAILY_OPEN_MS, child_exit_stream="contiguous parent quotes",
                            exit_lead_seconds=EXIT_LEAD, stop_buffer_points=1,
                            commission=0, additional_slippage=request.extra_cost_points, spread="archived bid/ask"),
                branches={mode: dict(summary=summarize(cases), cases=cases)
                          for mode, cases in results.items()})
    if request.phase2:
        response["request"]["phase2"] = True
        response["zone_version"] = crt_entries.VERSION
        response["policy"]["ob_lookback"] = crt_entries.OB_LOOKBACK
        response["entries"] = {
            mode: {kind: dict(summary=crt_entries.comparison_summary(cases, results[mode]),
                              cases=cases) for kind, cases in variants.items()}
            for mode, variants in entries.items()
        }
    if request.phase3:
        response["request"]["phase3"] = True
        response["request"]["child_frame"] = f"M{fine//60}"
        response.update(confluence_version=phase3.VERSION, peer=peers[0], child_frame=f"M{fine//60}")
        response["confluence"] = {
            name: {mode: {kind: dict(cases=cases, summary=phase3.summary(
                cases, results[mode], entries[mode].get(kind, results[mode])))
                for kind, cases in group.items()} for mode, group in study.items()}
            for name, study in studies.items()
        }
    if ranges:
        response["request"]["expanded"] = True
        response["range_version"] = crt_ranges.VERSION
        response["policy"]["range_warmup_days"] = crt_ranges.WARMUP
        response["comparisons"] = ranges.result(results, entries)
    return response


@router.get("/examples")
def examples():
    try:
        return {"items":crt_review.examples()}
    except OSError as exc:
        raise HTTPException(409, "The MyTreade chart index is unavailable") from exc


@router.post("/backtest")
def run(request: Study):
    return replay(backtest, request)


@router.post("/sessions")
def run_sessions(request: SessionStudy):
    return replay(session_backtest, request)


@router.post("/phase7")
def run_phase7(request: CostStudy):
    return replay(phase7_backtest, request)


@router.post("/ny-reversal")
def run_new_york(request: NewYorkStudy):
    return replay(ny_backtest, request)


def replay(study, request):
    if not RUNNING.acquire(blocking=False):
        raise HTTPException(409, "A three-candle study is already running")
    try:
        return study(request)
    except OSError as exc:
        raise HTTPException(409, "Quote archive unavailable. Check storage/midnight-history.") from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        RUNNING.release()
