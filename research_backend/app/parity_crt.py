"""Frozen bid/ask CRT comparisons, with immediate receipt in source order.

These are isolated research windows. The parent studies use H4/M15 CISD with
M3 refinement, the session study uses SB AM Early sweep, and New York accepts
the native reversal settings. No archive scanner, forward registration, costs,
portfolio sizing or broker authority is part of this adapter.
"""
from dataclasses import asdict
from datetime import date, timedelta

import numpy as np

from . import crt_confluence, crt_entries, crt_ny, crt_peers, crt_phase7, crt_ranges, crt_sessions
from . import parity_crt_cases as cases, parity_crt_stream, three_candle_backtest as batch
from . import three_candle_crt as crt
from .markets.contracts import digest
from .midnight_market import Bar, group_minutes, stamp
from .parity_crt_cases import DURATION, HOUR, Window

PARENTS = ("crt/phase1", "crt/phase2", "crt/phase3", "crt/combined")
NY = ("crt/phase7", "crt/ny-close", "crt/ny-intrabar")
EXCLUSIONS = {"crt/forward": "Requires the registered forward comparison and its pinned source manifest."}


def _window(ref, window):
    day = date.fromisoformat(window.day)
    if window.symbol not in crt_peers.PEERS or day.weekday() >= 5:
        raise ValueError("Unsupported CRT symbol or session")
    if ref in PARENTS:
        start = stamp(day, 9)
        return day, start-5*DURATION, start, start+DURATION
    if ref == "crt/sessions":
        start, end = crt_sessions.bounds(day, "SB AM")
        return day, start-4500, start, end
    if ref in NY:
        start, _ = crt_sessions.bounds(day, "NY AM")
        return day, start-14*HOUR, start, start+10*HOUR
    raise ValueError("Unsupported CRT study")


def _check(tape, first, end):
    # The streaming comparison requires a complete M1 grid. A missing minute
    # cannot be interpolated, and equal timestamps retain their supplied order.
    if not 1 <= len(tape) <= 200_000:
        raise ValueError("Expected a bounded quote window")
    previous = first*1000
    required = first//60
    for ms, bid, ask in tape:
        if (any(type(n) is not int for n in (ms, bid, ask)) or not 0 < bid <= ask <= 10**12
                or not previous <= ms < end*1000 or ms//60000 > required):
            raise ValueError("Invalid CRT quote or discontinuous grid")
        previous, required = ms, ms//60000 + 1
    if required != end//60:
        raise ValueError("Incomplete CRT window")


def _check_previous(previous, day):
    # Session labels are closing dates. A Monday study expects Thursday's
    # New York open through Friday close, including across a DST weekend.
    prior_close = day - timedelta(days=1)
    while prior_close.weekday() >= 5:
        prior_close -= timedelta(days=1)
    expected = stamp(prior_close - timedelta(days=1), 17)
    if (not isinstance(previous, Bar) or any(type(v) is not int for v in previous.record().values())
            or previous.t != expected or previous.v <= 0
            or not 0 < previous.l <= min(previous.o, previous.c)
            <= max(previous.o, previous.c) <= previous.h <= 10**12):
        raise ValueError("Invalid previous FX session")


def _bars(tape, begin, end, width):
    a, b = tape[:, 0].searchsorted([begin*1000, end*1000])
    return batch.build_bars(tape[a:b], begin, end-begin, width)[1]


def _parent(ref, day, first, start, end, q, peer):
    high = _bars(q, first, start, DURATION)
    pattern = crt.setup(high)
    if not pattern:
        return dict(status="no_setup", known_ms=start*1000)
    prior = _bars(q, first, start, 900)[-64:]
    middle = _bars(q, start, end, 900)
    quotes = q[q[:, 0].searchsorted(start*1000):]
    base = dict(crt.simulate(pattern, prior, middle, quotes, start, DURATION, 900, "CISD"), session=str(day))
    if ref == "crt/phase1":
        return base
    variants = crt_entries.compare(base, crt_entries.zone_steps(prior, middle, start, 900),
                                   quotes, DURATION, 900, None)
    if ref == "crt/phase2":
        return variants["FVG"]
    paired = _bars(peer, first, end, 900) if len(peer) else []
    # Select the peer-required branch even for an empty feed. Its native check
    # then records peer_gap instead of silently omitting the strategy.
    peers = dict(available=True), {b.t:b for b in prior+middle}, {b.t:b for b in paired}
    child = (_bars(q, start-DURATION, start, 180)[-64:], _bars(q, start, end, 180), quotes, 180, None)
    study = crt_confluence.compare(pattern, high, prior, middle, DURATION, 900, "CISD", base, variants, child, peers)
    if ref == "crt/phase3":
        return study["BOTH"]["LEVEL"]
    comparisons = crt_ranges.Comparisons()
    comparisons.add("CISD", base, variants["FVG"], study, child, middle, 900, quotes, DURATION, None)
    return comparisons.rows["CISD"]["All phases"][0]


def _batch(ref, window, bounds, settings):
    day, first, start, end = bounds
    q = np.asarray(window.quotes, dtype=np.int64)
    peer = np.asarray(window.peer, dtype=np.int64).reshape(-1, 3)
    if ref in PARENTS:
        return _parent(ref, day, first, start, end, q, peer)
    if ref == "crt/sessions":
        return crt_sessions.session_trade(group_minutes(q[:, 0], q[:, 1]), q, day, "SB AM", "CISD", "Early sweep")
    hours = _bars(q, first, end, HOUR)
    paired = _bars(peer, first, end, HOUR) if len(peer) else []
    if ref == "crt/phase7":
        return crt_phase7.attempt(day, window.previous, hours, paired, batch.ny_five(q, day, 1),
                                  batch.ny_five(peer, day, 1), q, None)
    result = batch.ny_comparison(day, window.previous, hours, paired, q, None, settings)[ref.split("-")[1]]
    if result["status"] == "level_passed":
        # A breach at the exact breakout millisecond beats even a preceding
        # same-stamp quote. Use the first observed breach as the rejection time.
        result["known_ms"] = next(ms for ms, bid, _ in window.quotes if ms >= result["intermediate"]*1000
                                  and not min(result["stop"],result["target"]) < bid < max(result["stop"],result["target"]))
    return result


def _project(case, cutoff):
    status = case["status"]
    filled = "fill_ms" in case
    armed = "entry" in case and "confirmed" in case and status != "invalid_geometry"
    if armed:
        known = case.get("armed_ms", case.get("armed", case["confirmed"])*1000)
    elif status in ("peer_gap", "clock_mismatch", "no_prior_smt"):
        known = case["intermediate"]*1000
    else:
        known = case.get("known_ms", cutoff*1000)
    return dict(decision=("BUY" if case["direction"] == "long" else "SELL") if armed else "WAIT",
                decision_ms=known, scale=100000, reason=status.upper(),
                proposal=case["entry"] if armed else None, price=case["entry"] if filled else None,
                fill_ms=case.get("fill_ms"), exit_ms=case.get("exit_ms"), exit_price=case.get("exit_price"))


def compare(ref: str, window: Window, *, case: str):
    """Compare one supplied, same-feed, complete window. No external data acquisition."""
    bounds = _window(ref, window)
    day, first, start, end = bounds
    _check(window.quotes, first, end)
    if window.peer:
        _check(window.peer, first, end)
    if window.previous is not None:
        if ref not in NY:
            raise ValueError("Daily gate requires a New York study")
        _check_previous(window.previous, day)
    settings = batch.NewYorkStudy(symbol=window.symbol, start=day, end=day, first_hour=window.first_hour,
                                  require_daily=window.require_daily, use_fvg=window.use_fvg,
                                  smt_reference=window.smt_reference)
    cutoff = crt_sessions.bounds(day,"NY AM")[1] if ref in NY else end
    history = _batch(ref, window, bounds, settings)
    streamed = parity_crt_stream.replay(ref, window, bounds, settings)
    return dict(ref=ref, case=case, inputs=digest([ref, asdict(window)]),
                history=_project(history, cutoff), stream=_project(streamed, cutoff))


def verify():
    parent = cases.parent()
    ny = cases.new_york()
    session_smt = cases.new_york(phase7=True, first_hour=7, smt_reference="session",
                                  require_daily=True, use_fvg=False)
    return [
        compare("crt/phase1", parent, case="H4 sweep and M15 CISD retest"),
        compare("crt/phase1", cases.parent(short=True), case="Mirrored short with ask exit"),
        compare("crt/phase1", cases.parent(ambiguous=True), case="Both parent boundaries swept"),
        compare("crt/phase2", parent, case="Fresh M15 gap limit"),
        compare("crt/phase2", cases.parent(no_fill=True), case="Retest never reached"),
        compare("crt/phase3", parent, case="SMT and M3 child confirmation"),
        compare("crt/phase3", cases.parent(missing=True), case="Missing peer at M15 confirmation"),
        compare("crt/combined", parent, case="SMT, child gap, session and range half"),
        compare("crt/sessions", cases.session(), case="Early sweep before Silver Bullet AM"),
        compare("crt/phase7", cases.new_york(phase7=True), case="M5 shift waits for H1 close"),
        compare("crt/phase7", cases.new_york(phase7=True, missing=True), case="Missing NY peer"),
        compare("crt/ny-close", ny, case="Wait for M5 close"),
        compare("crt/ny-intrabar", ny, case="Observed bid break and later retest"),
        compare("crt/ny-intrabar", cases.new_york(conflict=True), case="Same millisecond invalidation"),
        compare("crt/ny-close", cases.new_york(use_fvg=False, no_fill=True), case="Level limit expires"),
        compare("crt/ny-close", session_smt, case="Session SMT with daily sweep, wick only"),
        compare("crt/ny-intrabar", session_smt, case="Session SMT with daily sweep, time exit"),
    ]
