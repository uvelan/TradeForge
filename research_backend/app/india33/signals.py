"""Unfunded comparison rules. Supplying a quote does not create an order."""

from dataclasses import dataclass
from fractions import Fraction
from math import ceil, isfinite
from statistics import fmean, median

from .market import asof, entry_batch, natural
from .signals_replay import trail as trail
from .signals_screen import positive, require


class ExecutionUnknown(ValueError):
    """The first eligible ask cannot be established from the available path."""


@dataclass(frozen=True)
class Opening:
    decision: int
    latency: int
    expiry: int
    stop: int
    limit: int
    opening: int
    session: str = "fixture"

    def check(self, listing):
        positive(self.latency, self.expiry, self.stop, self.limit, self.opening, listing.tick)
        require(natural(self.decision) and self.decision + self.latency < self.expiry, "Invalid decision window")
        require(self.stop < self.opening <= self.limit, "Opening outside range")
        require(all(v % listing.tick == 0 for v in (self.stop, self.opening, self.limit)), "Illegal tick")

    def enter(
        self, q, listing, at, generation, *, veto=False, protection=True, affordable=True, reward=True, continuous=True
    ):
        """Validate a single first-ask candidate. Use first() to consume a complete path."""
        self.check(listing)
        if continuous is not True:
            raise ExecutionUnknown("Interrupted quote path")
        entry_batch((q,), (listing,), at, generation, session=self.session)
        ask = q.ask
        require(
            self.decision + self.latency <= ask.at - q.error
            and ask.at + q.error < ask.received - q.error
            and ask.received + q.error < at < self.expiry,
            "Ask timing or expiry",
        )
        require(veto is False and protection is True and affordable is True and reward is True, "Entry checks changed")
        require(self.stop < ask.price <= self.limit, "First ask outside range")
        return ask.price

    def first(self, observations, listing, generation, until, *, continuous, **gates):
        """Consume verified chronological pairs. No second chance at a cheaper ask."""
        self.check(listing)
        if continuous is not True:
            raise ExecutionUnknown("Quote path incomplete")
        last = self.decision
        for q, at in observations:
            if not last < at <= until:
                raise ExecutionUnknown("Unproven receipt order")
            if at >= self.expiry:
                break
            last = at
            if q.ask is None or q.ask.at + q.error < self.decision + self.latency:
                continue
            return self.enter(q, listing, at, generation, **gates)
        if until < self.expiry:
            raise ExecutionUnknown("Still pending")
        return None


def intraday_entry(q, listing, at, generation, *, bar_end, decision, close, buffer, session="fixture"):
    positive(buffer)
    require(
        bar_end <= decision <= bar_end + 45000 and decision < at < bar_end + 60000 and at + buffer < close,
        "Intraday window",
    )
    entry_batch((q,), (listing,), at, generation, session=session)
    require(
        min(q.trade, q.ask.at) - q.error > decision and q.ask.at + q.error < q.ask.received - q.error,
        "Later trade and ask required",
    )
    return q.ask.price


def net_target(entry, stressed_bid, fees, tick, multiple, *, resistance=None):
    """Constant full round-trip fixture fees. Executable prices already contain spread."""
    positive(entry, tick)
    require(
        natural(stressed_bid)
        and natural(fees)
        and stressed_bid < entry
        and entry % tick == stressed_bid % tick == 0
        and isfinite(multiple)
        and multiple > 0,
        "Invalid reward inputs",
    )
    loss = entry - stressed_bid + fees
    target = ceil((entry + fees + Fraction(str(multiple)) * loss) / tick) * tick
    require(resistance is None or target <= resistance, "Insufficient room after fees")
    return target


@dataclass(frozen=True)
class Trigger:
    reason: str
    at: int
    price: int | None


@dataclass(frozen=True)
class Protection:
    stop: int | None
    target: int | None
    due: int
    latency: int

    def __post_init__(self):
        positive(self.latency, self.due)
        if self.stop is not None:
            positive(self.stop)
        if self.target is not None:
            positive(self.target)
            require(self.stop is not None and self.stop < self.target, "Invalid barriers")

    def observe(self, at, bid, *, mandatory=False, prior=None):
        """A validated bid may be absent. The timer and mandatory reasons remain active."""
        if bid is not None:
            positive(bid)
        reasons = (
            ("stop", bid is not None and self.stop is not None and bid <= self.stop),
            ("mandatory", mandatory),
            ("target", bid is not None and self.target is not None and bid >= self.target),
            ("timer", at >= self.due),
        )
        for reason, active in reasons:
            if prior and prior.reason == reason:
                if reason == "target" and not active and at >= self.due:
                    continue
                return prior
            if active:
                return Trigger(reason, at, bid)
        return None

    def executable(self, trigger, observed, bid):
        """Applied after independent bid validation and before the ledger's quantity fence."""
        return bool(
            trigger
            and natural(bid, 1)
            and observed >= trigger.at + self.latency
            and (trigger.reason != "target" or bid >= self.target)
        )


def arm(name, entry, due, latency, tick, *, setup_low=None, fees=None, resistance=None):
    positive(entry, tick)
    require(entry % tick == 0, "Illegal entry")
    stop = target = None
    if name in ("stop", "raw"):
        stop = ceil(Fraction(entry * 998, 1000 * tick)) * tick
        if name == "raw":
            target = ceil(Fraction(entry * 1004, 1000 * tick)) * tick
    elif name == "structure":
        positive(setup_low)
        stop = ((setup_low - 1) // tick) * tick
        target = net_target(entry, stop, fees, tick, 2, resistance=resistance)
    else:
        require(name == "time", "Unknown protection arm")
    require(stop is None or 0 < stop < entry, "Stop not executable")
    return Protection(stop, target, due, latency)


@dataclass(frozen=True)
class Label:
    """A prior out-of-fold result. Gross is signed trading P&L before charges."""

    cell: tuple
    session: int
    decision: int
    matured: int
    risk: int
    gross: int | None
    fees: int
    out_of_fold: bool = True
    executable: bool = True


def forecast(facts, cell, cutoff, block, endpoints, seed, minimum=1.5):
    """Select one immutable setup, venue, exit, horizon and training volatility band."""
    require(len(cell) == 5 and all(v is not None for v in cell), "Incomplete training cell")
    rows = {}
    for fact in asof(facts, cutoff).values():
        label = fact.value
        if label.cell != cell:
            continue
        if not (
            label.executable is True
            and label.out_of_fold is True
            and natural(label.session)
            and natural(label.decision)
            and natural(label.matured)
            and label.decision < label.matured <= min(fact.published, fact.received)
            and natural(label.risk, 1)
            and type(label.gross) is int
            and natural(label.fees)
        ):
            return None
        rows.setdefault(label.session, []).append((label.gross - label.fees) / label.risk)
    return calibrate(rows, block, endpoints, seed, minimum)


def calibrate(session_multiples, block, endpoints, seed, minimum=1.5):
    """Lower bound for one frozen, prior out-of-fold cell.

    Include zero no-fills and adverse bounded outcomes in the supplied session
    vectors. Unbounded or empty inputs withhold the forecast. This is a training
    screen, not the sealed study's comparative inference.
    """
    if not (natural(block, 1) and natural(endpoints, 1) and natural(seed) and isfinite(minimum)):
        return None
    n = len(session_multiples)
    if n < max(60, 2 * block):
        return None
    rows = [session_multiples[k] for k in sorted(session_multiples)]
    if not all(rows):
        return None
    raw = [x for row in rows for x in row]
    if not all(type(v) in (float, int) and isfinite(v) for v in raw) or not min(raw) < 0 < max(raw):
        return None
    if median(v for v in raw if v > 0) < max(minimum, 1.5):
        return None

    import numpy as np

    means = np.array([fmean(row) for row in rows])
    draws = max(10000, 2000 * endpoints)
    lower = []
    for length in (block, 2 * block):
        rng = np.random.default_rng([seed, length])
        results = np.empty(draws)
        batch = max(1, min(512, 250000 // n))
        for i in range(0, draws, batch):
            count = min(batch, draws - i)
            starts = rng.integers(0, n - length + 1, (count, ceil(n / length)))
            indices = (starts[:, :, None] + np.arange(length)).reshape(count, -1)[:, :n]
            results[i : i + count] = means[indices].mean(axis=1)
        k = ceil(draws / (20 * endpoints)) - 1
        lower.append(float(np.partition(results, k)[k]))
    return min(lower) if min(lower) > 0 else None


def demo(horizon):
    from .signals_demo import rows

    return rows(horizon)
