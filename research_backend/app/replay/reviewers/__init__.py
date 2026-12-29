"""Offline reviewer controls. No model calls or synthetic delivery of missing evidence."""

import json
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from typing import Literal, Protocol

from ..clock import Access, Decision, Delivery, Quote, Request, Tick, reserve
from ..opportunities import MINUTE, Bar, Parent

POLICIES = ("gap", "immediate", "wait_trend", "wait_quality", "matched", "trend", "quality")


@dataclass(frozen=True, slots=True)
class Context:
    move15: int | None
    move60: int | None
    middle_open: int | None
    middle_close: int | None
    available: Tick

    def encode(self) -> bytes:
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

    @classmethod
    def from_source(cls, record: dict, available: Tick) -> "Context":
        """Arithmetic audit only. A stored finish time cannot establish delivery."""
        bars = record.get("facts", {}).get("bars", [])
        changes = record.get("context", {}).get("changes", {})
        middle = bars[1] if len(bars) == 3 and isinstance(bars[1], dict) else {}
        return cls(changes.get("move_15m"), changes.get("move_60m"), middle.get("open"), middle.get("close"), available)

    @classmethod
    def from_bars(cls, parent: Parent, bars: tuple[Bar, ...], available: Tick) -> "Context":
        """Use only closed M1 records published through the frozen context tick."""
        history: dict[int, Bar] = {}
        for bar in sorted(bars, key=lambda b: b.sequence):
            if bar.instrument != parent.instrument or bar.close_ms > parent.close_ms:
                continue
            if Tick(bar.published_ms, bar.sequence).visible(available) is True:
                history[bar.close_ms] = bar

        def price(minutes: int, index: int = 3) -> int | None:
            bar = history.get(parent.close_ms - minutes * MINUTE)
            if bar is None or not bar.closed or bar.close_ms > bar.published_ms:
                return None
            value = bar.bid[index]
            return value if type(value) is int and value > 0 else None

        def change(minutes: int) -> int | None:
            current, previous = price(0), price(minutes)
            return None if current is None or previous is None else current - previous

        return cls(change(15), change(60), price(1, 0), price(1), available)


def trend_rule(side: str, context: Context) -> Literal["PASS", "SKIP", "UNAVAILABLE"]:
    a, b, start, end = context.move15, context.move60, context.middle_open, context.middle_close
    if side not in ("BUY", "SELL") or any(type(v) is not int for v in (a, b, start, end)):
        return "UNAVAILABLE"
    if start is None or end is None or a is None or b is None or min(start, end) <= 0:
        return "UNAVAILABLE"
    sign = 1 if side == "BUY" else -1
    return "PASS" if all(sign * v > 0 for v in (a, b, end - start)) else "SKIP"


@dataclass(frozen=True, slots=True)
class Review:
    request: Request
    delivery: Delivery | None
    cost_cents: int = 0

    def __post_init__(self):
        if type(self.cost_cents) is not int or self.cost_cents < 0:
            raise ValueError("invalid compute cost")


@dataclass(frozen=True, slots=True)
class Bundle:
    context: Context
    trend: Review
    quality: Review


class Event(Protocol):
    @property
    def tick(self) -> Tick: ...

    @property
    def quote(self) -> Quote | None: ...

    @property
    def access(self) -> Access: ...


def policy(name: str, bundles: Mapping[str, Bundle], *, latency_ms: int = 250) -> Callable[[Parent, Event], Decision]:
    """Review hook for a portfolio that independently checks the retest, access and deadlines."""
    if name not in POLICIES:
        raise ValueError("unknown reviewer policy")
    frozen = dict(bundles)

    def evaluate(parent: Parent, event: Event) -> Decision:
        if name == "gap":
            return Decision("PROVEN", "BASELINE")
        bundle = frozen.get(parent.formation_id)
        if bundle is None or event.quote is None:
            return Decision("UNKNOWN", "MISSING_EVIDENCE")
        context = bundle.context
        if name == "immediate":
            visible = context.available.visible(event.tick)
            if visible is None or context.available.ms < parent.close_ms:
                return Decision("UNKNOWN", "CONTEXT_ORDER")
            if visible is False:
                return Decision("DENIED", "WAIT_CONTEXT")
        else:
            review = bundle.quality if name in ("wait_quality", "quality") else bundle.trend
            request, delivery = review.request, review.delivery
            if request.close_ms != parent.close_ms:
                return Decision("UNKNOWN", "PARENT_MISMATCH")
            if name == "matched" and (
                request.inputs != context.encode()
                or not parent.close_ms <= context.available.ms <= request.requested_ms
            ):
                return Decision("UNKNOWN", "FROZEN_INPUTS")
            # Ignore a valid binary opinion for the paired controls only. Preserve errors and timing.
            if name not in ("trend", "quality") and delivery and delivery.verdict == "SKIP":
                delivery = replace(delivery, verdict="PASS")
            decision = reserve(
                request,
                delivery,
                event.quote,
                event.tick,
                event.access,
                snapshot_digest=parent.snapshot_digest,
                touch=True,
                latency_ms=latency_ms,
            )
            if decision.status != "PROVEN" or name != "matched":
                return decision
        verdict = trend_rule(parent.side, context)
        if verdict == "UNAVAILABLE":
            return Decision("UNKNOWN", "CONTEXT_UNAVAILABLE")
        if verdict == "SKIP":
            return Decision("DENIED", "RULE_SKIP")
        return Decision("PROVEN", "RULE_PASS", event.quote.quote_id)

    return evaluate
