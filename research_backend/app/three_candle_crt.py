"""MyTreade lesson 11. Independent historical study, never an execution signal.

Prices are integer 1e-5 units. Bar timestamps are opening seconds; quote times
are epoch milliseconds. Only the third candle can contain an entry or a fill.
"""
from collections import Counter
from dataclasses import dataclass

from .midnight_market import Bar

VERSION = "MYTREADE_CRT_2"
FRAMES = {"D1/H1": (86400, 3600), "H4/M15": (14400, 900)}
MAX_GAP_MS = 300_000
DAILY_OPEN_MS = 900_000
KEY_HISTORY = 20
EXIT_LEAD = 300


@dataclass(frozen=True)
class Setup:
    side: int
    key: Bar
    first: Bar
    raid: Bar

    @property
    def target(self):
        return self.first.h if self.side == 1 else self.first.l

    @property
    def stop(self):
        return self.raid.l - 1 if self.side == 1 else self.raid.h + 1


def pivot(bars, index, side, radius):
    """Strict low for long support, strict high for short resistance."""
    def price(b):
        return b.l if side == 1 else -b.h

    return all(price(bars[index]) < price(bars[j])
               for j in range(index-radius, index+radius+1) if j != index)


def setup(history):
    """Previous *completed* two bars, with a defended level known before C1."""
    if len(history) < 5:
        return None
    first, raid = history[-2:]
    low, high = raid.l < first.l, raid.h > first.h
    if low == high or not first.l < raid.c < first.h:
        return None
    side = 1 if low else -1
    prior = history[:-2][-KEY_HISTORY:]
    for i in range(len(prior)-2, 0, -1):
        if not pivot(prior, i, side, 1):
            continue
        level = prior[i].l if low else prior[i].h
        if (first.l <= level <= first.h and side*(first.c-level) > 0
                and all(side*(bar.c-level) >= 0 for bar in prior[i+1:])):
            return Setup(side, prior[i], first, raid)
    return None


def confirmation(prior, bar, side, mode):
    """Return the broken level and its source time. Never use future pivots."""
    body = side*(bar.c-bar.o)
    if not prior or body <= 0:
        return None
    if mode == "CISD":
        i = len(prior)
        while i and side*(prior[i-1].c-prior[i-1].o) < 0:
            i -= 1
        if 0 < i < len(prior) and side*(bar.c-prior[i].o) > 0:
            return prior[i].o, prior[i].t
        return None
    if mode != "MSS":
        raise ValueError("Unknown CRT confirmation")
    if body*2 < bar.h-bar.l:
        return None
    # The counter-swing must end a move against the trade. Require a lower
    # swing high for longs (higher low for shorts) and a fresh close through it.
    swings = []
    for i in range(len(prior)-3, 1, -1):
        if pivot(prior, i, -side, 2):
            swings.append((i, prior[i].h if side == 1 else prior[i].l))
            if len(swings) == 2:
                break
    if len(swings) == 2:
        (i, level), (_, older) = swings
        if (side*(level-older) < 0 and side*(bar.c-level) > 0
                and all(side*(b.c-level) <= 0 for b in prior[i+1:])):
            return level, prior[i].t
    return None


def first_true(mask):
    return int(mask.argmax()) if mask.any() else len(mask)


def find_confirmation(pattern, prior, bars, start, duration, step, mode, gap_at, *, after=None):
    """Common CRT gate. Stop at the first confirmation, independent of the entry policy."""
    side, target, stop = pattern.side, pattern.target, pattern.stop
    outcome = dict(start=start, direction="long" if side == 1 else "short",
                   key_time=pattern.key.t, key=pattern.key.l if side == 1 else pattern.key.h,
                   first=pattern.first.record(), raid=pattern.raid.record(), stop=stop, target=target)
    deadline = (start + duration - EXIT_LEAD)*1000
    history = list(prior)
    signal = None
    # A target already visited or broken thesis expires even before confirmation.
    for bar in bars:
        if (bar.t+step)*1000 >= deadline:
            break
        if bar.h >= max(target, stop) or bar.l <= min(target, stop):
            return dict(outcome, status="level_passed")
        if after is None or bar.t >= after:
            signal = confirmation(history, bar, side, mode)
        if signal:
            break
        history.append(bar)
    if not signal:
        interrupted = gap_at is not None and gap_at < deadline
        return dict(outcome, status="data_gap" if interrupted else "no_confirmation")

    entry, source = signal
    confirmed = bar.t + step
    return dict(outcome, confirmed=confirmed, level_time=source, entry=entry)


def execute(outcome, quotes, deadline, gap_at, *, entry_end=None):
    """A missing signal bar ends entry eligibility, not an existing position.

    Callers supply quotes only up to the first actual quote outage. Child
    candles can end earlier than this executable stream.
    """
    entry, stop, target = outcome["entry"], outcome["stop"], outcome["target"]
    side = 1 if outcome["direction"] == "long" else -1
    decision = outcome.get("armed", outcome["confirmed"])
    risk = side*(entry-stop)
    if risk <= 0 or side*(target-entry) <= 0:
        return dict(outcome, status="invalid_geometry")
    # A decision at close cannot act on a quote with the same timestamp.
    q = quotes[quotes[:, 0].searchsorted(decision*1000, side="right"):]
    expiry = deadline if entry_end is None else min(entry_end, deadline)
    entry_cutoff = expiry if gap_at is None else min(expiry, gap_at)
    pending = q[:q[:, 0].searchsorted(entry_cutoff)]
    price_in, price_out = (2, 1) if side == 1 else (1, 2)
    cancel = first_true((side*(pending[:, 1]-target) >= 0) | (side*(pending[:, 1]-stop) <= 0))
    fill = first_true(side*(pending[:, price_in]-entry) <= 0)
    if cancel < fill:
        return dict(outcome, status="cancelled")
    # A bid wick may touch a fresh buy block without the ask reaching the
    # limit. Do not leave that order open for a second visit.
    if outcome.get("zone", {}).get("kind") == "OB":
        before = pending[:fill, 1]
        touched = first_true(side*(before-entry) <= 0)
        if (side*(before[touched:]-entry) > 0).any():
            return dict(outcome, status="block_used")
    if fill == len(pending):
        return dict(outcome, status="data_gap" if gap_at is not None and gap_at < expiry else "expired")

    # Resting limit at its requested price, no favorable gap improvement.
    q = q[fill:]
    outcome = dict(outcome, fill_ms=int(q[0, 0]), risk_points=risk, spread=int(q[0, 2]-q[0, 1]))
    prices = q[:, price_out]
    idx = first_true((side*(prices-stop) <= 0) | (side*(prices-target) >= 0) | (q[:, 0] >= deadline))
    if idx == len(q):
        return dict(outcome, status="unresolved_fill")
    exit_price = int(prices[idx])
    if side*(exit_price-stop) <= 0:
        reason = "stop"
    elif side*(exit_price-target) >= 0:
        reason, exit_price = "target", target
    else:
        reason = "time"
    points = side*(exit_price-entry)
    return dict(outcome, status=reason, exit_ms=int(q[idx, 0]), exit_price=exit_price,
                points=points, r=points/risk)


def simulate(pattern, prior, bars, quotes, start, duration, step, mode, gap_at=None):
    """Run one independent Phase 1 C3 attempt."""
    outcome = find_confirmation(pattern, prior, bars, start, duration, step, mode, gap_at)
    if "confirmed" not in outcome:
        return outcome
    return execute(outcome, quotes, (start+duration-EXIT_LEAD)*1000, gap_at)


def summarize(cases):
    closed = [c for c in cases if "r" in c]
    total = peak = drawdown = gains = losses = 0.0
    for c in closed:
        total += c["r"]
        gains += max(c["r"], 0)
        losses += max(-c["r"], 0)
        peak = max(peak, total)
        drawdown = max(drawdown, peak-total)
    wins = sum(c["r"] > 0 for c in closed)
    return dict(setups=len(cases), confirmed=sum("confirmed" in c for c in cases),
                fills=sum("fill_ms" in c for c in cases), closed=len(closed), wins=wins,
                win_pct=100*wins/len(closed) if closed else None,
                net_r=total, drawdown_r=drawdown, profit_factor=gains/losses if losses else None,
                pips=sum(c["points"] for c in closed)/10, outcomes=dict(Counter(c["status"] for c in cases)))
