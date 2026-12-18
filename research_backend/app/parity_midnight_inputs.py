"""In-memory parity fixtures. These integer books are invented, never broker partitions."""
from datetime import UTC, date, datetime, timedelta
from dataclasses import dataclass

from scripts.midnight_strategy_fixture import m3

from .midnight_market import Bar, stamp
from .markets.contracts import digest


@dataclass(frozen=True)
class Tape:
    """One native branch. Seconds for calendar and cutoffs, milliseconds for quote clocks.

    Quotes arrive at their market timestamps, in supplied order for ties. A delayed
    peer is a separate publication and cannot backdate a vote.
    """
    day: date
    variant: str
    symbol: str
    branch: str
    arm: int
    cutoff: int
    ticks: tuple[tuple[int, int, int], ...]
    previous: Bar | None
    evening: tuple[Bar, ...]
    calendar: dict | None


def _calendar(start, news):
    coverage = [dict(id="synthetic-"+c, currency=c, source="local", start=start, end=start+86400,
                     published=start, complete=True) for c in ("GBP","USD")]
    events = [] if not news else [dict(id="test", currency="USD", impact="high", title="Synthetic release",
                                       at=news, published=news, source="update", status="scheduled")]
    def source(name, at, rows):
        return dict(id=name, url="https://example.invalid/synthetic", timezone="UTC",
                    retrieved_utc=datetime.fromtimestamp(at, UTC).isoformat(), sha256=digest(rows))
    sources = [source("local", start, coverage)]
    if news:
        sources.append(source("update", news, events))
    return dict(schema=1, taxonomy="Synthetic parity only", sources=sources, coverage=coverage, events=events)


def _setup(i):
    # The earlier sweep, a separate M15 rejection and an M3 break are
    # intentionally distinct. The context-first fixture inserts a later sweep.
    if i == 4:
        return 133220, 133225, 132780, 133222
    if i < 40:
        return m3(i)
    if i == 40:
        return 133070, 133080, 133060, 133070
    if i == 41:
        return 133070, 133090, 133058, 133068
    if i < 45:
        return 133065, 133070, 133050, 133057
    if i < 50:
        return 133045, 133048, 133025, 133030
    if i < 55:
        return 133015, 133025, 132995 if i == 52 else 133005, 133010
    if i < 60:
        return 133010, 133030 if i == 56 else 133018, 133002, 133012
    if i == 60:
        return 133012, 133013, 132764, 132780
    return 132780, 132980, 132760, 132775


def sample(variant, scenario="fill", *, day=date(2026, 6, 8), branch="short", shift=0):
    if scenario not in ("fill", "volume", "stop", "news", "stale"):
        raise ValueError("Unknown synthetic scenario")
    start = stamp(day)
    simultaneous = variant in ("strict","baseline")
    context = variant == "context"
    decision = 44 if simultaneous else 63 if context else 62
    arm = 61 if context else 42
    quotes = []
    for i in range(decision):
        if simultaneous:
            bar = m3(i)
        elif context and i==60:
            bar = (133012, 133091, 133002, 133012)
        else:
            bar = _setup(i-int(context and i>60))
        every = 2 if i == decision-2 and scenario!="volume" else 4
        for sec in range(0, 180, every):
            price = bar[sec//45]
            if branch == "long":
                price = 266000-price
            quotes.append(((start+i*180+sec)*1000, price+shift, price+shift+2))
    at = start + decision*180
    edge = 133040 if simultaneous else 132980
    if branch == "long":
        edge = 266000-edge
    edge += shift
    # The formation tick itself crosses the limit. Execution must wait for
    # latency, skip the first non-executable touch, then respect equal-ms order.
    executable = edge if branch=="short" else edge-2
    wait = executable+(-1 if branch=="short" else 1)
    hit = executable+(2 if branch=="short" else -2)
    if scenario=="stop":
        hit = executable+(200 if branch=="short" else -200)
    for ms, price in ((0, executable),(1, wait),(350, wait),(350, hit)):
        if scenario=="stale" and ms:
            continue
        quotes.append((at*1000+ms, price, price+2))
    previous, evening = None, ()
    if variant in ("context","external"):
        prior = day-timedelta(days=1)
        while prior.weekday() >= 5:
            prior -= timedelta(days=1)
        previous = Bar(stamp(prior-timedelta(days=1), 17), 133000+shift, 133600+shift,
                       132400+shift, 133000+shift, 9600)
        evening = tuple(Bar(t, 133000+shift, 133030+shift, 132970+shift, 133000+shift, 5)
                        for t in range(stamp(day-timedelta(days=1),17), start,60))
    return Tape(day, variant, "GBPUSD", branch, start+arm*180, at+(6 if scenario=="stale" else 1),
                tuple(quotes), previous, evening, _calendar(start, at if scenario=="news" else None))
