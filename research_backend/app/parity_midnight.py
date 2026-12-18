"""Compare the five frozen Midnight gates and first entry on supplied observations.

This never calls the broker-backed snapshot function. The archive evaluator
receives a batch. The monitor sees physically truncated LiveSession instances
and walks eligible quotes independently from the historical fill simulator.
"""
from bisect import bisect_right
from dataclasses import replace
from datetime import date, datetime, timedelta

import numpy as np

from scripts import midnight_backtest

from . import midnight_detector, midnight_monitor
from .markets.contracts import digest
from .midnight_calendar import Calendar
from .midnight_live import LiveSession
from .midnight_market import Bar, stamp
from .midnight_policy import calendar_gate
from .parity_midnight_inputs import Tape, sample
from .strategy_midnight import rules_for

VARIANTS = ("strict", "baseline", "sequential", "external", "context")
SCALE = 100000
TERMINAL = {"qualified", "invalidated", "expired", "ambiguous", "rejected", "unresolved"}


def _check(tape):
    if (tape.variant not in VARIANTS or tape.symbol not in ("GBPUSD", "AUDUSD")
            or tape.branch not in ("short", "long") or type(tape.day) is not date or tape.day.weekday() >= 5):
        raise ValueError("Unsupported Midnight scope")
    start, end = stamp(tape.day), stamp(tape.day, 5)
    if (type(tape.arm) is not int or not stamp(tape.day, 2) < tape.arm < end or tape.arm % 180
            or type(tape.cutoff) is not int or not start <= tape.cutoff <= end
            or len(tape.ticks) > 200_000):
        raise ValueError("Invalid Midnight cut")
    previous = start*1000
    for ms, bid, ask in tape.ticks:
        if (not all(type(v) is int for v in (ms, bid, ask))
                or not previous <= ms <= end*1000 or not 0 < bid <= ask <= 10**12):
            raise ValueError("Unordered or invalid Midnight book")
        previous = ms
    prior = tape.day-timedelta(days=1)
    while prior.weekday() >= 5:
        prior -= timedelta(days=1)
    opening = stamp(tape.day-timedelta(days=1), 17)
    if (tape.previous and tape.previous.t != stamp(prior-timedelta(days=1), 17) or
            any(not opening <= b.t < start or b.t%60 for b in tape.evening)
            or len({b.t for b in tape.evening}) != len(tape.evening)):
        raise ValueError("Unclosed external context")
    if tape.calendar is not None:
        # The native calendar indexes revisions by published time. Never let
        # a subsequently retrieved revision travel back to that earlier cutoff.
        retrieved = {s["id"]: datetime.fromisoformat(s["retrieved_utc"].replace("Z","+00:00"))
                     for s in tape.calendar["sources"]}
        for key in ("coverage","events"):
            for row in tape.calendar[key]:
                known = retrieved.get(row["source"])
                if not known or not known.tzinfo or known.timestamp()!=row["published"]:
                    raise ValueError("This fixture requires contemporaneous calendar receipts")


def _input(tape):
    return dict(day=tape.day.isoformat(), variant=tape.variant, symbol=tape.symbol, arm=tape.arm,
                branch=tape.branch, cutoff=tape.cutoff, ticks=tape.ticks,
                previous=tape.previous.record() if tape.previous else None,
                evening=[b.record() for b in tape.evening], calendar=tape.calendar,
                rules=rules_for(tape.variant), scale=SCALE, clock="ARRIVAL_AT_MARKET_TIME")


def _calendar(tape, through=None):
    body = tape.calendar
    if body is None:
        return None
    if through is not None:
        body = dict(body)
        for key in ("coverage", "events"):
            body[key] = [r for r in body[key] if r["published"] <= through]
        used = {r["source"] for k in ("coverage", "events") for r in body[k]}
        body["sources"] = [s for s in body["sources"] if s["id"] in used]
    return Calendar(body, digest(body))


class _Archive:
    """Separate batch reducer for the historical evaluator's market protocol."""
    parts = {}

    def __init__(self, tape):
        self.tape = tape

    def session(self, day, *, external=False):
        tape = self.tape
        if day != tape.day:
            raise ValueError("Session mismatch")
        minutes = {b.t:b for b in tape.evening} if external else {}
        rows = []
        for ms, bid, ask in tape.ticks:
            if ms > tape.cutoff*1000:
                break
            rows.append((ms,bid,ask))
            t = ms//60000*60
            prior = minutes.get(t)
            minutes[t] = (Bar(t,prior.o,max(prior.h,bid),min(prior.l,bid),bid,prior.v+1)
                          if prior else Bar(t,bid,bid,bid,bid,1))
        return np.asarray(rows, dtype=np.int64).reshape(-1,3), minutes, tape.previous


def _select(cases, tape):
    return next((c for c in cases if c["arm"] == tape.arm and c["branch"] == tape.branch), None)


def _decision(tape, case):
    trace = []
    for event in case["events"] if case else ():
        trace.append(event)
        if event["state"] in TERMINAL:
            break
    last = trace[-1] if trace else {}
    state = last.get("state", "waiting")
    terminal = state in TERMINAL
    qualified = state == "qualified"
    plan = case["plan"] if qualified else {}
    return dict(decision=("BUY" if tape.branch=="long" else "SELL") if qualified else
                "REJECTED" if terminal else "WAIT",
                decision_ms=(last["at"] if terminal else tape.cutoff)*1000,
                reason="PENDING" if qualified else last.get("reason", state.upper()),
                scale=SCALE, price=None, fill_ms=None, limit=plan.get("entry"),
                stop=plan.get("stop"), target=plan.get("target"), trace=digest(trace),
                activation_ms=None, outcome_ms=None, quote_price=None, quote_index=None)


def historical(tape: Tape):
    """Native historical detection, risk plan, admission and ordered quote execution."""
    _check(tape)
    _, cases = midnight_backtest.evaluate(_Archive(tape), tape.symbol, tape.day, "synthetic",
        rules_for(tape.variant), tape.variant, tape.cutoff, _calendar(tape))
    case = _select(cases, tape)
    result = _decision(tape, case)
    if result["limit"] is None:
        return result
    for event in case["events"]:
        if event["state"] == "order":
            result["activation_ms"] = event["ms"]
        if event["state"] == "filled":
            ref = event["quote"]
            return dict(result, reason="FILLED", price=event["price"], fill_ms=event["ms"],
                        outcome_ms=event["ms"], quote_index=ref["row"], quote_price=ref[event["side"]])
        if event["state"] in ("unfilled","invalidated","unresolved"):
            return dict(result, reason=event["reason"], outcome_ms=event["ms"])
    return result


def _entry(tape, case, result):
    # Independent pending-limit walk through the first entry or cancellation.
    # Later thesis updates and concurrent qualified orders are outside this test.
    rules = rules_for(tape.variant)
    cfg = rules["variants"][tape.variant]
    start = result["decision_ms"] + rules["latency_ms"]
    end = tape.cutoff*1000
    close = stamp(tape.day, rules["end_hour"])*1000
    if end >= result["decision_ms"]+180000:
        raise ValueError("A second M3 thesis evaluation needs separate evidence")
    if start > end:
        return result
    if start >= close:
        return dict(result, reason="SESSION_END", outcome_ms=start)
    result["activation_ms"] = start
    strict = tape.variant != "baseline"
    previous = case["decision_quote"]["ms"] if case["decision_quote"] else start
    currencies = (tape.symbol[:3], tape.symbol[3:])
    calendar = _calendar(tape, tape.cutoff)
    cancellation = None
    if strict and calendar:
        window = cfg["news_exclusion_minutes"]
        for sec in (start//1000, *calendar.changes(currencies, start//1000, tape.cutoff, window)):
            status = calendar_gate(calendar, currencies, sec, window)
            if status != "PASS":
                cancellation = max(start, sec*1000), status
                break
    def timeout(through):
        age = cfg["quote_max_age_ms"] if strict else rules["quote_gap_ms"]
        deadline = previous + age + 1
        if cancellation and cancellation[0] <= min(deadline, through):
            return dict(result, reason=cancellation[1], outcome_ms=cancellation[0])
        if deadline <= through:
            return dict(result, reason="STALE_QUOTE" if strict else "QUOTE_GAP", outcome_ms=deadline)
        return None

    side = 1 if tape.branch=="long" else -1
    plan = case["plan"]
    for index, (ms,bid,ask) in enumerate(tape.ticks):
        if ms < start:
            continue
        if ms > end:
            break
        timed = timeout(ms)
        if timed:
            return timed
        previous = ms
        if ms >= close:
            return dict(result, reason="SESSION_END", outcome_ms=close)
        entry, exit_price = (ask,bid) if side==1 else (bid,ask)
        if strict:
            if ask-bid > cfg["spread_max_points"] or ask-bid > plan["risk"]*cfg["spread_max_risk_fraction"]:
                return dict(result, reason="SPREAD_GATE", outcome_ms=ms)
            advance = side*(exit_price-plan["entry"])
            if advance >= cfg["maximum_progress"]*abs(plan["target"]-plan["entry"]):
                return dict(result, reason="EXHAUSTED_TARGET", outcome_ms=ms)
        if side*(exit_price-plan["stop"]) <= 0:
            return dict(result, reason="STOP_BEFORE_FILL", outcome_ms=ms)
        if side*(entry-plan["entry"]) <= 0:
            return dict(result, reason="FILLED", price=plan["entry"], fill_ms=ms, outcome_ms=ms,
                        quote_price=entry, quote_index=index)
    return timeout(end) or dict(result, reason="NO_RETEST" if end>=close else "PENDING",
                                outcome_ms=close if end>=close else None)


def streamed(tape: Tape):
    """Use only prefixes visible at successive native decision boundaries."""
    _check(tape)
    rules = rules_for(tape.variant)
    cfg = rules["variants"][tape.variant]
    evening = {b.t:b for b in tape.evening}
    case = None
    # Monitor polls are closed-bar snapshots. A later arrival cannot be used
    # to amend the branch once an actionable or rejected decision was sealed.
    for cutoff in range(tape.arm, tape.cutoff+1, 180):
        n = bisect_right(tape.ticks, cutoff*1000, key=lambda tick: tick[0])
        ticks = np.asarray(tape.ticks[:n], dtype=np.int64).reshape(-1,3)
        market = LiveSession(tape.day, ticks, tape.previous, evening)
        q, minutes, previous = market.session(tape.day, external=tape.variant in ("external","context"))
        cases, _ = midnight_detector.detect(tape.symbol, tape.day, minutes, q, previous,
                                            cfg, rules, tape.variant, cutoff, _calendar(tape, cutoff))
        case = _select(cases, tape)
        if not case or case["events"][-1]["state"] not in TERMINAL:
            continue
        result = _decision(tape, case)
        if result["limit"] is None:
            return result
        if any(c is not case and c.get("decision") and c["events"][-1]["state"]=="qualified" for c in cases):
            raise ValueError("Overlapping order priority requires a portfolio fixture")
        return _entry(tape, case, result)
    return _decision(tape, case)


def compare(tape: Tape, name: str):
    return dict(ref="midnight/"+tape.variant, case=name, inputs=digest(_input(tape)),
                history=historical(tape), stream=streamed(tape))


def _submission(tape, result):
    orders = []
    if result and result["decision"] in ("BUY","SELL"):
        orders.append(dict(case=digest([tape.symbol,tape.arm,tape.branch]),
                           decision=result["decision_ms"]//1000, side=tape.branch, pattern=tape.variant))
    # Confirmation is a separate monitor policy. Assume retention for this
    # synthetic routing check only. Neither a fill nor a return can vote.
    return dict(symbol=tape.symbol, day=tape.day.isoformat(), orders=dict(control=orders, regime=orders))


def confirmation(local: Tape, peer: Tape, received_ms: int | None, name: str):
    """Compare a point-in-time submission join with the monitor's actual peer gate."""
    if local.symbol != peer.symbol or local.day != peer.day or local.variant != peer.variant:
        raise ValueError("Incompatible monitor inputs")
    if received_ms is not None and (type(received_ms) is not int or received_ms < peer.cutoff*1000):
        raise ValueError("Invalid peer clock")
    cutoff = local.cutoff*1000
    timely = received_ms is not None and received_ms <= cutoff
    def project(result, accepted):
        return dict(result, decision=result["decision"] if accepted else "WAIT",
                    reason="PEER_CONFIRMED" if accepted else "PEER_UNAVAILABLE")

    left = historical(local)
    if left["limit"] is None or left["decision_ms"] != cutoff:
        raise ValueError("Expected a decision-boundary monitor check")
    right = historical(peer) if timely else None
    match = bool(right and right["decision_ms"] == cutoff and left["decision"] == right["decision"])
    observed = streamed(local)
    counterpart = streamed(peer) if timely else None
    voted = midnight_monitor.confirm("brokers-mt5", _submission(local, observed),
                                     {"exness": _submission(peer, counterpart)})
    return dict(ref="midnight/"+local.variant, case=name,
                inputs=digest(["SYNTHETIC_RETAINED_SUBMISSIONS",_input(local),_input(peer),received_ms]),
                history=project(left, match), stream=project(observed, bool(voted["orders"]["confirmed"])))


def verify():
    result = []
    for variant in VARIANTS:
        tape = sample(variant)
        result.extend([compare(tape, "Limit retest"),
                       compare(replace(tape, cutoff=tape.cutoff-2), "Before decision"),
                       compare(sample(variant, "stop"), "Stop before fill"),
                       compare(sample(variant, "volume"), "Insufficient volume")])
        if variant != "baseline":
            result.append(compare(sample(variant, "stale"), "Stale pending order"))
            result.append(compare(sample(variant, "news"), "Late news publication"))
        else:
            result.append(compare(replace(sample(variant, "stale"), cutoff=tape.cutoff+60),
                                  "Missing execution quotes"))
        if variant in ("sequential","external","context"):
            result.append(compare(sample(variant, branch="long"), "Long ask retest"))
    book, peer = sample("strict"), sample("strict", shift=100)
    at = book.cutoff-1
    for when, label in ((at*1000,"on time"), (at*1000+1,"one ms late"), (None,"missing")):
        result.append(confirmation(replace(book, cutoff=at), replace(peer, cutoff=at),
                                   when, "Monitor peer overlay · "+label))
    return result
