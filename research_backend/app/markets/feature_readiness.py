"""Pure, as-of rolling feature checks. The inputs are pinned feature_cache snapshots."""
import re

from ..recording_engine import FRAMES, MINUTE, SIDES
from .contracts import valid_symbol
from .eligibility import MAX_AGE_MS
from .feature_cache import MAX_MINUTES
from .feature_projection import OVERLAP

MAX_INT = 2**53 - 1
PRICE_FIELDS = ("open", "high", "low", "close")


def required_minutes(frame: str, lookback: int) -> int:
    """Include the entire partial frame. Never shorten a requested history to fit."""
    if (type(frame) is not str or frame not in FRAMES or type(lookback) is not int
            or not 1 <= lookback <= 200 or (lookback + 1) * FRAMES[frame] > MAX_MINUTES):
        raise ValueError("Unsupported timeframe or lookback")
    return (lookback + 1) * FRAMES[frame]


def _number(value, low=0, high=MAX_INT):
    return type(value) is int and low <= value <= high


def _key(value):
    return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{64}", value))


def _book(bid, ask):
    return _number(bid, 1, 10**12) and _number(ask, bid, 10**12)


def _minute_issue(row, expected):
    if row.get("source_id") != expected or row.get("reason") == "NO_SOURCE":
        return "OFF_SOURCE"
    if row.get("gap") is not False or row.get("reason") == "GAP":
        return "GAP"
    if row.get("closed") is not True or row.get("reason"):
        reason = row.get("reason")
        return reason if reason in ("WAIT_QUOTE", "WAIT_OVERLAP") else "NOT_CLOSED"
    if not _number(row.get("count"), 1) or not all(isinstance(row.get(s), dict) for s in SIDES):
        return "INVALID_BAR"
    if not all(_book(row["bid"].get(k), row["ask"].get(k)) for k in PRICE_FIELDS):
        return "INVALID_BAR"
    for side in SIDES:
        prices = row[side]
        if not all(prices["low"] <= prices[k] <= prices["high"] for k in ("open", "close")):
            return "INVALID_BAR"
    return None


def _aggregate(rows):
    bar = dict(start_ms=rows[0]["start_ms"], end_ms=rows[-1]["end_ms"], closed=True,
               count=sum(r["count"] for r in rows), late=any(r.get("late") is True for r in rows),
               revised=any(r.get("revised") is True for r in rows))
    for side in SIDES:
        bar[side] = dict(open=rows[0][side]["open"], high=max(r[side]["high"] for r in rows),
                         low=min(r[side]["low"] for r in rows), close=rows[-1][side]["close"])
    return bar


def _gap_in_window(gap, start, at):
    lo, hi = gap.get("start_ms"), gap.get("end_ms")
    if lo is None and hi is None:
        received = gap.get("received_ms")
        return not _number(received, 0, at) or received >= start
    return not (_number(lo) and _number(hi, lo + 1, at)) or hi > start


def _history(point, first, end, step, reasons):
    """Only a contiguous suffix of complete, closed frames is usable. Never bridge a hole."""
    minutes = {}
    for row in point["bars"]:
        start = row.get("start_ms")
        if not _number(start):
            reasons.append("MISALIGNED")
            continue
        if not first <= start < end:
            continue
        if (start % MINUTE or not _number(row.get("end_ms")) or row["end_ms"] != start + MINUTE
                or start in minutes):
            reasons.append("MISALIGNED")
            minutes[start] = None
            continue
        minutes[start] = row

    bars = []
    for base in range(first, end, step):
        rows = []
        for stamp in range(base, base + step, MINUTE):
            row = minutes.get(stamp)
            issue = _minute_issue(row, point["expected_source_id"]) if row else "MISSING_BAR"
            if issue:
                reasons.append(issue)
            else:
                rows.append(row)
        if len(rows) * MINUTE != step:
            bars.clear()
            continue
        bar = _aggregate(rows)
        if not _number(bar["count"], 1):
            reasons.append("INVALID_BAR")
            bars.clear()
        else:
            bars.append(bar)
    return bars


def _observation(point, health, lower, at, reasons):
    observed, received, published = (point.get(k) for k in ("observed_ms", "received_ms", "published_ms"))
    if not _book(point.get("bid"), point.get("ask")):
        reasons.append("INVALID_BOOK")
    if not (_number(observed, lower, at) and _number(received, observed, at)
            and _number(published, received, at) and _number(point.get("cursor"), 0, at)):
        reasons.append("CLOCK_INVALID")
        return
    health.update(age_ms=at - observed, receipt_lag_ms=received - observed)
    if health["age_ms"] > MAX_AGE_MS:
        reasons.append("STALE")
    if health["receipt_lag_ms"] > MAX_AGE_MS or received > (observed // MINUTE + 1) * MINUTE:
        reasons.append("LATE_RECEIPT")


def _leg(point, at, step, lookback):
    health = dict(identity=None, venue=None, symbol=None, status="MISSING", active=False,
                  source_ok=False, age_ms=None, receipt_lag_ms=None, expected_close_ms=None,
                  last_close_ms=None, available_bars=0, ready=False, reasons=["MISSING"])
    if not point:
        return health, []

    reasons = []
    status = point.get("status")
    if not isinstance(status, str) or not re.fullmatch("[A-Z][A-Z0-9_]{0,55}", status):
        status = "UNKNOWN"
    if status != "OPEN":
        reasons.append(status)
    if point.get("active") is not True:
        reasons.append("TRANSPORT_DEGRADED")
    venue, symbol = point.get("venue"), point.get("symbol")
    if (not _key(point.get("identity")) or venue not in ("FX", "NSE", "BSE")
            or not isinstance(symbol, str) or not valid_symbol(venue, symbol)):
        health.update(status="INVALID_INSTRUMENT", reasons=["INVALID_INSTRUMENT"])
        return health, []
    health.update(identity=point["identity"], venue=venue, symbol=symbol, status=status,
                  active=point.get("active") is True)
    session, capture = point.get("session_start_ms"), point.get("capture_start_ms", 0)
    if not (_number(session, 0, at) and _number(capture, 0, at)) or session % MINUTE:
        health.update(reasons=[*reasons, "CLOCK_INVALID"])
        return health, []
    # FX has a UTC grid, even across UTC midnight. Cash resets its grid after each break.
    # Never re-anchor a frame to a capture that joined the session late.
    anchor = 0 if venue == "FX" else session
    lower = max(session, capture)
    end = at - (at - anchor) % step
    start = max(end - step * lookback, lower + (anchor - lower) % step)
    if status == "OPEN":
        health["expected_close_ms"] = end
    bars = []
    if point.get("gaps_truncated"):
        reasons.append("GAPS_TRUNCATED")
    if (point.get("last_gap_seq", 0) > (point.get("quote_seq") or 0)
            or any(_gap_in_window(gap, min(start, at), at) for gap in point["gaps"])):
        reasons.append("GAP")
    if point.get("observed_ms") is None:
        reasons.append("NO_QUOTE")
    else:
        if not _number(point.get("seq"), 1) or not _number(point.get("quote_seq"), 1, point["seq"]):
            reasons.append("INVALID_SEQUENCE")
        _observation(point, health, lower, at, reasons)
        source = point.get("source_id")
        if not _key(source) or point.get("expected_source_id") != source:
            reasons.append("OFF_SOURCE")
        else:
            if status == "OPEN":
                bars = _history(point, start, end, step, reasons)
                if bars and (not _number(point.get("cursor"), end + OVERLAP) or at < end + OVERLAP):
                    reasons.append("WAIT_OVERLAP")
                    bars.clear()
                if bars and not _number(point.get("observed_ms"), end, at):
                    reasons.append("WAIT_QUOTE")
                    bars.clear()
            health["source_ok"] = "OFF_SOURCE" not in reasons
    if len(bars) < lookback:
        reasons.append("WARMUP")
    health.update(available_bars=len(bars), last_close_ms=bars[-1]["end_ms"] if bars else None,
                  reasons=list(dict.fromkeys(reasons)), ready=not reasons)
    return health, bars


def _features(bars, point):
    # Fixed-point units in the primary's price scale, round half up only once.
    result = dict(spread=point["ask"] - point["bid"])
    for side in SIDES:
        closes = [row[side]["close"] for row in bars]
        result[side + "_sma"] = (sum(closes) + len(closes) // 2) // len(closes)
        result[side + "_change"] = closes[-1] - closes[0]
    return result


def evaluate(primary: dict | None, peers: list[dict | None], *, at_ms: int, frame: str, lookback: int):
    """Evaluate a single causal cut across up to four instruments. No account or order authority."""
    required_minutes(frame, lookback)
    if not _number(at_ms) or len(peers) > 3:
        raise ValueError("Invalid clock or peer count")
    step = FRAMES[frame] * MINUTE
    main, bars = _leg(primary, at_ms, step, lookback)
    reasons = ["PRIMARY_MISSING" if r == "MISSING" else r for r in main["reasons"]]
    seen = {main["identity"]}
    others = []
    for peer in peers:
        health, _ = _leg(peer, at_ms, step, lookback)
        if health["identity"]:
            if health["identity"] in seen:
                health["reasons"].append("DUPLICATE")
            seen.add(health["identity"])
            if main["expected_close_ms"] is not None and (
                    health["expected_close_ms"] != main["expected_close_ms"]
                    or (main["last_close_ms"] and health["last_close_ms"] != main["last_close_ms"])):
                health["reasons"].append("MISALIGNED")
        health["reasons"] = list(dict.fromkeys(health["reasons"]))
        health["ready"] = not health["reasons"]
        reasons.extend("PEER_" + r for r in health["reasons"])
        others.append(health)
    return dict(ready=not reasons, reasons=list(dict.fromkeys(reasons)), at_ms=at_ms, frame=frame,
                lookback=lookback, primary=main, peers=others, bars=bars, order_authority=False,
                features=None if reasons else _features(bars, primary))
