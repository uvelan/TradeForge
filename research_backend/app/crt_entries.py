"""MyTreade lessons 3–6. Lower-frame retest zones for a confirmed CRT.

Times are epoch seconds, prices are integer points. Each step consumes one
closed child bar. A flipped zone retains its original evidence and bounds.
"""
from dataclasses import asdict, dataclass, replace

from .fvg import gap_bounds
from .three_candle_crt import EXIT_LEAD, confirmation, execute, pivot, summarize

VERSION = "MYTREADE_CRT_ZONES_2"
KINDS = ("FVG", "OB", "IFVG", "BREAKER")
OB_LOOKBACK = 5


@dataclass(frozen=True)
class Zone:
    kind: str
    side: int
    lower: int
    upper: int
    source: int
    formed: int
    impulse: int
    gap_low: int
    gap_high: int
    structure: str | None = None
    structure_time: int | None = None
    failed: int | None = None
    failure_break: str | None = None

    @property
    def entry(self):
        return self.upper if self.side == 1 else self.lower

    def touched(self, bar):
        return bar.l <= self.upper if self.side == 1 else bar.h >= self.lower

    def flipped(self, bar, step, event):
        if self.failed is not None or bar.l > self.upper or bar.h < self.lower:
            return None
        crossed = bar.c < self.lower if self.side == 1 else bar.c > self.upper
        if not crossed or (self.kind == "OB" and not event):
            return None
        return replace(self, kind="IFVG" if self.kind == "FVG" else "BREAKER",
                       side=-self.side, failed=bar.t+step, failure_break=event)


def structure(prior, bar, side):
    """Phase 1 MSS, or a continuation close with higher highs/lows (mirrored for shorts)."""
    if confirmation(prior, bar, side, "MSS"):
        return "MSS"
    swings = {1: [], -1: []}
    for i in range(len(prior)-3, 1, -1):
        for direction, points in swings.items():
            if len(points) < 2 and pivot(prior, i, direction, 2):
                points.append((i, prior[i].l if direction == 1 else prior[i].h))
        if all(len(points) == 2 for points in swings.values()):
            break
    if not all(len(points) == 2 and side*(points[0][1]-points[1][1]) > 0
               for points in swings.values()):
        return None
    i, level = swings[-side][0]
    if side*(bar.c-level) > 0 and all(side*(b.c-level) <= 0 for b in prior[i+1:]):
        return "BOS"
    return None


def formations(history, step, events):
    """The impulse is B. Require its linked break on B or C for an order block."""
    if len(history) < 3:
        return
    a, b, c = history[-3:]
    bounds = gap_bounds(a.h, a.l, c.h, c.l)
    if not bounds:
        return
    direction, lower, upper = bounds
    side = 1 if direction == "BULLISH" else -1
    body = side*(b.c-b.o)
    if body <= 0 or 2*body < b.h-b.l:
        return
    gap = Zone("FVG", side, lower, upper, a.t, c.t+step, b.t, lower, upper)
    yield gap

    for breaking in (b, c):
        event = events.get((breaking.t, side))
        if event:
            break
    else:
        return
    for i in range(len(history)-3, max(-1, len(history)-3-OB_LOOKBACK), -1):
        origin = history[i]
        if side*(origin.c-origin.o) >= 0:
            continue
        block = replace(gap, kind="OB", lower=origin.l, upper=origin.h,
                        source=origin.t, structure=event, structure_time=breaking.t+step)
        # The departure candle can overlap the origin. Any later return
        # before the gap is known consumes the block.
        departed = False
        for child in history[i+1:]:
            if departed and block.touched(child):
                return
            if side*(child.c-block.entry) > 0:
                departed = True
        if departed:
            yield block
        return


def zone_steps(prior, bars, start, step):
    """Yield only new formations and flips at each C3 close."""
    history, active, events = [], [], {}
    block_sources = set()
    for bar in [*prior, *bars]:
        if history and bar.t != history[-1].t+step:
            # No weekend-spanning gap or unobserved block failure.
            history, active, events = [], [], {}
        for side in (1, -1):
            event = structure(history, bar, side)
            if event:
                events[bar.t, side] = event
        remaining, created = [], []
        for zone in active:
            if not zone.touched(bar):
                remaining.append(zone)
                continue
            flip = zone.flipped(bar, step, events.get((bar.t, -zone.side)))
            if flip:
                created.append(flip)
            else:
                # A touched parent is never eligible as fresh again. Keep
                # it only for a later failure if the far edge held.
                far = zone.lower if zone.side == 1 else zone.upper
                if zone.side*(bar.c-far) >= 0:
                    remaining.append(zone)
        history.append(bar)
        parents = []
        for parent in formations(history, step, events):
            if parent.kind == "OB":
                if parent.source in block_sources:
                    continue
                block_sources.add(parent.source)
            parents.append(parent)
        active = remaining + parents
        if bar.t >= start:
            yield bar, created + parents


def compare(base, steps, quotes, duration, step, gap_at):
    """One independent resting limit per kind, subject to the same CRT clock."""
    if "confirmed" not in base:
        return {kind: dict(base) for kind in KINDS}
    # Only copy the setup and confirmation. Phase 1 execution is independent.
    fields = ("session", "start", "direction", "key_time", "key", "first", "raid",
              "stop", "target", "confirmed", "level_time")
    common = {k: base[k] for k in fields}
    common["confirmation_price"] = base["entry"]
    side = 1 if base["direction"] == "long" else -1
    stop, target = base["stop"], base["target"]
    end = base["start"]+duration-EXIT_LEAD
    results = {}
    reason = "data_gap" if gap_at is not None and gap_at < end*1000 else "no_zone"
    for bar, active in steps:
        now = bar.t+step
        if now < base["confirmed"]:
            continue
        if now >= end:
            break
        if bar.h >= max(target, stop) or bar.l <= min(target, stop):
            reason = "level_passed"
            break
        for zone in reversed(active):
            if zone.kind in results or zone.side != side:
                continue
            # Only the creation/flip bar can arm a fresh order.
            if (zone.failed or zone.formed) != now or side*(bar.c-zone.entry) <= 0:
                continue
            if not min(target, stop) < zone.entry < max(target, stop):
                continue
            order = dict(common, zone=asdict(zone), armed=now, entry=zone.entry)
            results[zone.kind] = execute(order, quotes, end*1000, gap_at)
    return {kind: results.get(kind, dict(common, status=reason)) for kind in KINDS}


def comparison_summary(cases, baseline):
    """Pair on the CRT window within the same feed, symbol, frame and confirmation."""
    matched = []
    for case, base in zip(cases, baseline, strict=True):
        if (case["start"], case["direction"]) != (base["start"], base["direction"]):
            raise ValueError("Mismatched CRT windows")
        if "r" in case and "r" in base:
            matched.append(case["r"]-base["r"])
    return dict(summarize(cases), armed=sum("armed" in c for c in cases),
                matched_closed=len(matched), matched_delta_r=sum(matched) if matched else None)
