"""Matched offline opening ranges. Independent outcomes use only later observable quote sides."""

import hashlib
from fractions import Fraction
from pathlib import Path
from typing import Literal

from pydantic import Field

from ..contracts_v2 import ID, Record, Snapshot, Stamp
from ..india33.market import Listing, Quote, reduction
from ..india33.signals import Protection, intraday_entry
from ..india33.signals_screen import Bar, validate, vwap
from ..india_workspace import Positive
from ..research_agent import digest

MINUTE = 60000


class Rules(Record):
    stop_paise: Positive
    latency_ms: Positive
    fees_paise: Stamp
    session: ID
    opens_ms: Positive
    closes_ms: Positive
    generation: Positive


class Frame(Record):
    stock: Bar
    index: Bar
    known_ms: Positive
    committed: Positive
    prior_volumes: tuple[Stamp, ...] = Field(min_length=20, max_length=20)


class Observation(Record):
    checked_ms: Positive
    committed: Positive
    quote: Quote


class Tape(Record):
    snapshot: Snapshot
    listing: Listing
    rules: Rules
    history_known_ms: Stamp
    frames: tuple[Frame, ...]
    observations: tuple[Observation, ...]
    continuous: bool


class Result(Record):
    minutes: Literal[15, 30]
    status: Literal["no-trigger", "late", "unavailable", "unfilled", "open", "unpriced", "closed"]
    signal_ms: Stamp | None
    decision_ms: Stamp | None
    signal_position: Stamp | None
    entry_bound_ms: Stamp | None
    due_ms: Stamp | None
    entry_paise: Stamp | None
    trigger: Literal["stop", "inside", "timer"] | None
    net_paise: int | None
    strategy_sha256: str
    data_sha256: str
    config_sha256: str


def _validate(tape):
    snap = tape.snapshot
    rules = tape.rules
    stock = tape.listing
    stock.validate()
    if (
        snap.scope.horizon != "intraday"
        or snap.scope.venue != stock.venue
        or snap.scope.subject != stock.issuer
        or not tape.history_known_ms < rules.opens_ms <= snap.scope.cutoff_ms <= rules.closes_ms
        or rules.stop_paise % stock.tick
        or rules.opens_ms >= rules.closes_ms
    ):
        raise ValueError("Wrong venue, scope, history or clock")
    for key in ("stock", "index"):
        if tape.frames:
            validate([getattr(row, key) for row in tape.frames], 1)
    previous = 0
    for i, frame in enumerate(tape.frames):
        end = rules.opens_ms + (i + 1) * 5 * MINUTE
        if (
            frame.stock.slot != i
            or frame.index.slot != i
            or frame.committed > snap.position
            or not end <= frame.known_ms <= snap.scope.cutoff_ms
            or frame.known_ms <= previous
        ):
            raise ValueError("Uncommitted or unordered completed bar")
        previous = frame.known_ms
    previous = rules.opens_ms
    for observation in tape.observations:
        if not previous < observation.checked_ms <= snap.scope.cutoff_ms or observation.committed > snap.position:
            raise ValueError("Uncommitted or unordered quote")
        previous = observation.checked_ms


def _signal(frames, slots):
    if len(frames) <= slots:
        return None
    peak = max(r.stock.high for r in frames[:slots])
    for i, row in enumerate(frames[slots:], slots):
        if row.stock.close <= peak:
            continue
        prior = sorted(row.prior_volumes)
        base = Fraction(prior[9] + prior[10], 2)
        market = vwap([f.index for f in frames[: i + 1]])
        if base and 2 * row.stock.volume >= 3 * base and market and row.index.close > market:
            return i, peak
    return None


def _run(tape, minutes, pins):
    spec = tape.rules
    frames = tape.frames
    end = due = entry = reason = decision = position = entry_bound = None

    def result(status, net=None):
        return Result(
            minutes=minutes,
            status=status,
            signal_ms=end,
            decision_ms=decision,
            signal_position=position,
            entry_bound_ms=entry_bound,
            due_ms=due,
            entry_paise=entry,
            trigger=reason,
            net_paise=net,
            **pins,
        )

    signal = _signal(frames, minutes // 5)
    if not signal:
        return result("no-trigger")
    index, peak = signal
    decision = frames[index].known_ms
    position = max(f.committed for f in frames[: index + 1])
    end = spec.opens_ms + (index + 1) * 5 * MINUTE
    due = end + 15 * MINUTE
    if decision > end + 45000 or due >= spec.closes_ms:
        return result("late")
    if not tape.continuous:
        return result("unavailable")
    ticks = iter(tape.observations)
    for event in ticks:
        if event.checked_ms <= decision:
            continue
        if event.checked_ms >= end + MINUTE:
            break
        try:
            entry = intraday_entry(
                event.quote,
                tape.listing,
                event.checked_ms,
                spec.generation,
                bar_end=end,
                decision=decision,
                close=spec.closes_ms,
                buffer=1,
                session=spec.session,
            )
        except (ValueError, TypeError):
            return result("unavailable")
        if entry <= spec.stop_paise:
            entry = None
            return result("unfilled")
        # Same lower clock bound as india33.intraday_entry. A delayed review cannot inherit the fill.
        entry_bound = min(event.quote.trade, event.quote.ask.at) - event.quote.error
        break
    if entry is None:
        return result("unfilled")
    protection = Protection(spec.stop_paise, None, due, spec.latency_ms)
    inside = next((f.known_ms for f in frames[index + 1 :] if f.stock.close <= peak), None)
    pending = None
    events = [(e.checked_ms, e) for e in ticks]
    if due <= tape.snapshot.scope.cutoff_ms:
        events.append((due, None))
    if inside is not None:
        events.append((inside, None))
    for at, event in sorted(events, key=lambda pair: pair[0]):
        bid = None
        if event and at < spec.closes_ms:
            try:
                bid = reduction(event.quote, tape.listing, at, spec.generation, 1, session=spec.session)
            except (ValueError, TypeError):
                pass
        if event and bid and protection.executable(pending, event.quote.bid.at - event.quote.error, bid):
            return result("closed", bid - entry - spec.fees_paise)
        if pending is None:
            pending = protection.observe(at, bid, mandatory=inside is not None and at >= inside)
            if pending:
                reason = "inside" if pending.reason == "mandatory" else pending.reason
    return result("unpriced" if pending else "open")


def compare(tape: Tape) -> tuple[Result, Result]:
    """Return I1 first and the registered 15-minute challenger second, including non-triggers."""
    tape = Tape.model_validate(tape)
    _validate(tape)
    pins = dict(
        strategy_sha256=hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        data_sha256=digest(tape.model_dump(mode="json", exclude={"rules"})),
        config_sha256=digest(tape.rules.model_dump(mode="json")),
    )
    return tuple(_run(tape, window, pins) for window in (30, 15))
