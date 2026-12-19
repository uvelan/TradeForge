"""Read-only Journal lessons for a single bounded paper or observation frame."""
import re

from fastapi import HTTPException

from .markets.contracts import valid_symbol
from .markets.feature_projection import MINUTE, OVERLAP

GAP = "indicator.fair_value_gap"
TREND = "cash.signal.trend"
VWAP = "cash.signal.vwap"
SPLIT = "invest.split"
RR = "trade.rr"
WAIT = "agent.abstain"
METHODS = (GAP, TREND, VWAP, SPLIT, RR, WAIT)
FIELDS = ("open", "high", "low", "close")
MAX_AGE_MS = 10_000  # Matches markets.eligibility without importing any provider for project().


def _check(ok):
    if not ok:
        raise ValueError("Invalid lesson evidence")


def _token(value):
    return type(value) is str and bool(re.fullmatch("[a-f0-9]{64}", value))


def _number(value, low=0, high=2**53-1):
    return type(value) is int and low <= value <= high


def _price(value):
    return _number(value, 1, 10**12)


def _instrument(item):
    symbol, venue = item["symbol"], item["venue"]
    _check(_token(item["identity"]) and venue in ("FX", "NSE", "BSE")
           and type(symbol) is str and valid_symbol(venue, symbol))
    decimals = (3 if symbol.endswith("JPY") else 5) if venue == "FX" else 2
    _check(type(item["scale"]) is int and item["scale"] == 10**decimals)
    _check(item["source"] in (("MT5", "OANDA_PRACTICE") if venue == "FX" else ("KITE", "UPSTOX")))
    return decimals


def _history(rows, at, observed):
    """Never read a forming candle's prices or bridge an absent minute."""
    _check(type(rows) is list and len(rows) <= 61)
    previous, completed = -1, []
    for row in rows:
        start, end = row["start_ms"], row["end_ms"]
        _check(_number(start, previous+1, at) and start % MINUTE == 0
               and _number(end) and end == start+MINUTE and type(row["closed"]) is bool)
        previous = start
        if not row["closed"]:
            continue
        _check(row.get("gap", False) is False and _number(row["count"], 1)
               and observed is not None and end <= observed and end+OVERLAP <= at)
        bid, ask = row["bid"], row["ask"]
        _check(all(_price(bid[k]) and _price(ask[k]) and bid[k] <= ask[k] for k in FIELDS))
        for side in (bid, ask):
            _check(all(side["low"] <= side[k] <= side["high"] for k in ("open", "close")))
        if completed and completed[-1]["end_ms"] != start:
            completed.clear()
        completed.append(row)
    return completed


def _condition(out, label, state, detail):
    out["conditions"].append(dict(label=label, state=state, detail=detail))


def _window(out, rows, count):
    end = out["at_ms"]//MINUTE * MINUTE
    available = 0
    for row in reversed(rows[-count:]):
        if row["end_ms"] != end - available*MINUTE:
            break
        available += 1
    _condition(out, "Completed bid candles", "PASSED" if available == count else "PENDING",
               f"{available} of {count} consecutive one-minute candles are complete at this cutoff.")
    return [r["bid"] for r in rows[-count:]] if available == count else None


def _gap(out, rows, scale):
    bids = _window(out, rows, 3)
    if not bids:
        return
    a, _, c = bids
    bullish = c["low"] > a["high"]
    bearish = c["high"] < a["low"]
    d = out["decimals"]
    low, high = (c["high"], a["low"]) if bearish else (a["high"], c["low"])
    if bullish or bearish:
        direction = "Bullish" if bullish else "Bearish"
        out["zone"] = dict(low=low/scale, high=high/scale)
        _condition(out, "Wick separation", "PASSED",
                   f"{direction} gap from {low/scale:.{d}f} to {high/scale:.{d}f}. "
                   "The first and third bid ranges are separate.")
    else:
        _condition(out, "Wick separation", "FAILED",
                   "The first and third wick ranges touch or overlap. A gap requires strict separation.")


def _trend(out, rows, scale):
    bids = _window(out, rows, 7)
    if not bids:
        return
    prior = [b["close"] for b in bids[:-1]]
    recent, full = sum(prior[-5:]), sum(prior)
    fast, slow = recent/(5*scale), full/(6*scale)
    out["levels"] = [dict(label="Prior 5 mean", price=fast), dict(label="Prior 6 mean", price=slow)]
    _condition(out, "Five above six", "PASSED" if recent*6 > full*5 else "FAILED",
               f"The prior five closes average ₹{fast:.4f}. The prior six average ₹{slow:.4f}.")
    latest = bids[-1]["close"]
    _condition(out, "Rising close", "PASSED" if latest > prior[-1] else "FAILED",
               f"The latest bid close is ₹{latest/scale:.2f} after ₹{prior[-1]/scale:.2f}. "
               "These checks describe the close-only paper baseline.")


def _reward(out, lane, scale):
    levels = [lane[k] for k in ("entry", "stop", "target")]
    planned, effective = lane["planned_rr_bps"], lane["effective_rr_bps"]
    if all(v is None for v in [*levels, planned, effective]):
        _condition(out, "Paper proposal", "PENDING", "No entry, stop and target are attached to this decision.")
        return
    _check(all(_price(v) for v in levels) and _number(planned, 1) and _number(effective, 1))
    entry, stop, target = levels
    _check(stop < entry < target or target < entry < stop)
    out["levels"] = [dict(label=label, price=value/scale)
                     for label, value in zip(("Entry", "Stop", "Target"), levels)]
    _condition(out, "Recorded reward per unit of risk", "PASSED",
               f"The paper plan records {planned/10000:.4f} before costs and {effective/10000:.4f} after costs.")
    _condition(out, "Minimum required", "UNAVAILABLE",
               "The chart omits the configured minimum and the exact amounts used to test it.")


def _decision(out, lane):
    status, reason = lane["status"], lane["reason"]
    for value in (status, reason):
        _check(value is None or type(value) is str and re.fullmatch("[A-Z][A-Z0-9_]{0,63}", value))
    _check(status)
    state = ("PASSED" if status in ("NO_SIGNAL", "BLOCKED", "REJECTED") else
             "FAILED" if status in ("RESERVED", "OPEN") else "PENDING")
    detail = status.replace("_", " ").lower()
    if reason:
        detail += " (" + reason.replace("_", " ").lower() + ")"
    _condition(out, "Paper proposal withheld", state, f"The last recorded paper decision was {detail}.")
    _condition(out, "Candidate comparison", "UNAVAILABLE",
               "This chart does not expose every candidate and its checks. It cannot establish an agent decision.")


def _render(lane, method, mode, view, at, quality, state):
    decimals = _instrument(lane)
    scale = lane["scale"]
    observed, decision = lane["observed_ms"], lane.get("decision_ms")
    _check(_number(at) and (observed is None or _number(observed, 0, at))
           and (decision is None or _number(decision, 0, at)))
    rows = _history(lane["bars"], at, observed)
    if method in (GAP, TREND):
        rows = rows[-3:] if method == GAP else rows[-7:]
    # The guided chart labels a candle at its close. Availability still
    # requires the later quote and overlap checked by _history above.
    bars = [dict(at_ms=r["end_ms"], **{k:r["bid"][k]/scale for k in FIELDS}) for r in rows]
    out = dict(mode=mode, view=view, order_authority=False, symbol=lane["symbol"], method=method,
               at_ms=at, observed_ms=observed, decision_ms=decision, decimals=decimals, quality=quality,
               conditions=[], bars=bars, levels=[])
    _condition(out, "Feed at cutoff", state, quality)
    if state != "PASSED":
        return out
    cash = lane["venue"] != "FX"
    if (cash and method == GAP) or (not cash and method in (TREND, VWAP, SPLIT)):
        _condition(out, "Lesson market", "UNAVAILABLE", "Choose a supported market for this lesson.")
    elif method == GAP:
        _gap(out, rows, scale)
    elif method in (TREND, VWAP):
        if method == TREND:
            _trend(out, rows, scale)
        _condition(out, "Traded volume and VWAP", "UNAVAILABLE",
                   "Quote counts cannot supply traded volume. The full volume-weighted rule cannot be verified.")
    elif method == SPLIT:
        _condition(out, "Dated split evidence", "UNAVAILABLE",
                   "A price change cannot establish a split ratio. This chart has no company action receipt.")
    elif mode != "PAPER":
        _condition(out, "Paper decision", "UNAVAILABLE", "Observation alone has no proposal or decision receipt.")
    elif method == RR:
        _reward(out, lane, scale)
    else:
        _decision(out, lane)
    return out


def _paper_lanes(page):
    _check(page["mode"] == "PAPER" and page["order_authority"] is False and _number(page["at_ms"]))
    view, state, lanes = page["view"], page["state"], page["lanes"]
    _check((view == "REPLAY" and state == "REPLAY") or
           (view in ("RESUME", "SNAPSHOT") and state in ("OFF", "RUNNING", "PAUSED", "EMERGENCY")))
    _check(type(lanes) is list and len(lanes) <= 4)
    result = {}
    for lane in lanes:
        _instrument(lane)
        _check(lane["identity"] not in result and _token(lane["receipt"])
               and _number(lane["decision_ms"], 0, page["at_ms"]))
        result[lane["identity"]] = lane
    return result


def project(page: dict, identity: str, method: str) -> dict:
    """Project one canonical paper chart using its own clock, including rewinds."""
    try:
        _check(_token(identity) and method in METHODS)
        lane = _paper_lanes(page)[identity]
        at, view = page["at_ms"], page["view"]
        observed, age = lane["observed_ms"], lane["age_ms"]
        fresh = lane["fresh"]
        _check(type(fresh) is bool)
        if observed is None:
            _check(not fresh and age is lane["bid"] is lane["ask"] is None)
            state, detail = "UNAVAILABLE", "No recorded quote"
        else:
            _check(_number(observed, 0, at) and _number(age) and age == at-observed
                   and _price(lane["bid"]) and _price(lane["ask"]) and lane["bid"] <= lane["ask"])
            if page["state"] in ("OFF", "PAUSED", "EMERGENCY"):
                state, detail = "UNAVAILABLE", "Paper monitoring is " + page["state"].lower()
            elif age > MAX_AGE_MS:
                state, detail = "EXPIRED", f"Stale quote, {age} ms old"
            elif not fresh:
                state, detail = "UNAVAILABLE", "Feed or session could not be verified"
            else:
                state, detail = "PASSED", f"Fresh quote, {age} ms old"
        label = "Recorded paper replay" if view == "REPLAY" else "Paper"
        return _render(lane, method, "PAPER", view, at, f"{label} · {detail}", state)
    except (KeyError, TypeError, ValueError, IndexError, OverflowError):
        raise ValueError("Invalid lesson evidence") from None


def _approved(plan):
    if plan["enabled"] is False:
        return {}
    from .markets import stream_plan
    _check(plan["enabled"] is True and _token(plan["revision"]) and plan["profile"] == stream_plan._profile())
    result = {}
    for group in plan["groups"]:
        for item in group["members"]:
            lane = dict(item, venue=group["venue"], source=group["provider"])
            _instrument(lane)
            _check(lane["identity"] not in result and len(result) < 4)
            result[lane["identity"]] = lane
    return result


def _assessment(conn, plan, member, method):
    from .markets import feature_checks, providers
    count = 3 if method == GAP else 7
    at = providers.now()
    request = feature_checks.Request(revision=plan["revision"], primary=member["identity"],
                                     frame="M1", lookback=count)
    # assess reads the causal snapshot. The review endpoint would persist a
    # receipt and emit a notification, which a Journal poll must never do.
    body = feature_checks.assess(conn, request, at)
    report = body["assessment"]
    main = report["primary"]
    _check(body["order_authority"] is report["order_authority"] is False
           and report["at_ms"] == body["at_ms"] == at and report["frame"] == "M1"
           and report["lookback"] == count and report["peers"] == []
           and main["available_bars"] == len(report["bars"]) <= count
           and all(main[k] == member[k] for k in ("identity", "venue", "symbol")))
    age = main["age_ms"]
    _check(age is None or _number(age, 0, at))
    observed = None if age is None else at-age
    reasons = set(report["reasons"])
    if report["ready"] is True:
        _check(main["ready"] is True and main["active"] is main["source_ok"] is True
               and main["status"] == "OPEN" and not reasons and not main["reasons"]
               and len(report["bars"]) == count and observed is not None
               and age <= MAX_AGE_MS and main["last_close_ms"] == main["expected_close_ms"] == at-at%MINUTE)
        state, detail = "PASSED", f"Fresh quote, {age} ms old"
    elif "STALE" in reasons or age is not None and age > MAX_AGE_MS:
        state, detail = "EXPIRED", "Stale observation"
    elif reasons and reasons <= {"WARMUP", "WAIT_QUOTE", "WAIT_OVERLAP", "MISSING_BAR"}:
        state, detail = "PENDING", f"Waiting for {count} consecutive completed bid candles"
    elif "OUTSIDE_SESSION" in reasons or "CLOSED" in reasons:
        state, detail = "EXPIRED", "Outside the approved session"
    elif "GAP" in reasons:
        state, detail = "UNAVAILABLE", "Gap in the recorded window"
    else:
        state, detail = "UNAVAILABLE", "No verified feed at this cutoff"
    lane = dict(member, observed_ms=observed, bars=report["bars"])
    return _render(lane, method, "OBSERVATION", "SNAPSHOT", at, "Observation · "+detail, state)


def _response(method, identity, page, paper, observations, conn=None, plan=None):
    lanes = observations | paper
    def rank(key):
        fx = lanes[key]["venue"] == "FX"
        wrong_market = (method == GAP and not fx) or (method in (TREND, VWAP, SPLIT) and fx)
        return wrong_market, key not in paper, key

    order = sorted(lanes, key=rank)
    if identity is None and order:
        identity = order[0]
    selected = identity if identity in lanes else None
    result = dict(mode="PAPER" if selected in paper or page["view"] == "REPLAY" else "OBSERVATION",
                  order_authority=False, selected=selected, projection=None, receipt=None,
                  options=[{k:lanes[key][k] for k in ("identity","symbol","venue")} for key in order])
    if selected in paper:
        result.update(projection=project(page, selected, method), receipt=paper[selected]["receipt"])
    elif selected:
        result["projection"] = _assessment(conn, plan, observations[selected], method)
    return result


def observe(method, identity=None, receipt=None):
    """Choose only an approved instrument. Never substitute current data for a replay."""
    from . import db, paper_charts
    from .markets import stream_plan
    _check(method in METHODS and (identity is None or _token(identity)) and (receipt is None or _token(receipt)))
    try:
        page = paper_charts.charts(receipt=receipt)
        paper = _paper_lanes(page)
        if receipt is not None:
            _check(page["view"] == "REPLAY")
            exact = {k:v for k,v in paper.items() if v["receipt"] == receipt}
            return _response(method, identity, page, exact, {})
        _check(page["view"] != "REPLAY")
        if page["state"] == "OFF":
            paper = {}
        with db.transaction() as conn:
            conn.execute("BEGIN")
            plan = stream_plan.read(conn)
            return _response(method, identity, page, paper, _approved(plan), conn, plan)
    except (HTTPException, KeyError, ValueError, TypeError, IndexError, StopIteration, OverflowError):
        raise ValueError("Lesson observation unavailable") from None
