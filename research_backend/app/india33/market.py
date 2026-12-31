"""Point-in-time evidence and protective quote contracts for synthetic replay only.

Millisecond UTC instants and integer paise. Nothing here opens a feed.
"""

from dataclasses import dataclass, fields, is_dataclass
from math import ceil
from statistics import median


def require(ok, why):
    if not ok:
        raise ValueError(why)


def natural(x, floor=0):
    return type(x) is int and floor <= x <= 2**63 - 1


@dataclass(frozen=True)
class Fact:
    key: str
    value: object
    published: int
    received: int
    sequence: int | None = None
    revision: int = 0
    valid_from: int = 0
    valid_to: int = 2**63 - 1
    source: str = "fixture"
    uncertainty: int = 0


def known(f, cutoff, sequence=None):
    """An order on the same trusted receipt clock is required for a tie."""
    require(all(natural(x) for x in [f.published, f.received, cutoff, f.uncertainty, f.revision]), "clock")
    latest = max(f.published, f.received) + f.uncertainty
    tied = (
        latest == cutoff
        and f.uncertainty == 0
        and natural(sequence)
        and natural(f.sequence)
        and f.sequence < sequence
        and f.published <= f.received
    )
    return latest < cutoff or tied


def same_evidence(a, b):
    """Compare typed fixture values without equating a Boolean to an amount or flag code."""
    if a is b:
        return True
    if type(a) is not type(b):
        return False
    if is_dataclass(a):
        return all(same_evidence(getattr(a, f.name), getattr(b, f.name)) for f in fields(a))
    if isinstance(a, (tuple, list)):
        return len(a) == len(b) and all(same_evidence(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict):
        return (
            all(type(k) is str for k in a)
            and all(type(k) is str for k in b)
            and a.keys() == b.keys()
            and all(same_evidence(a[k], b[k]) for k in a)
        )
    return a == b


def asof(facts, cutoff, sequence=None):
    heads = {}
    observed = {}
    for fact in facts:
        if not known(fact, cutoff, sequence) or not fact.valid_from <= cutoff < fact.valid_to:
            continue
        require(fact.key and fact.source, "missing provenance")
        old = heads.get(fact.key)

        def rank(v):
            return v.revision, v.published, v.received, v.sequence if v.sequence is not None else -1

        key = (fact.key, rank(fact))
        require(same_evidence(observed.setdefault(key, fact), fact), "conflicting evidence")
        if not old or rank(old) < rank(fact):
            heads[fact.key] = fact
    return heads


@dataclass(frozen=True)
class Listing:
    issuer: str
    key: str
    venue: str
    tick: int
    sector: str
    isin: str
    lot: int = 1
    restricted: bool = False
    segment: str = "EQ"

    def validate(self):
        require(
            all(type(x) is str and x.strip() for x in [self.key, self.issuer, self.sector, self.isin]),
            "listing identity",
        )
        require(self.venue in ("NSE", "BSE") and self.segment == "EQ" and natural(self.tick, 1), "market")
        require(natural(self.lot, 1), "lot")


@dataclass(frozen=True)
class Side:
    price: int
    size: int
    at: int
    received: int
    proof: str = "direct"


@dataclass(frozen=True)
class Quote:
    listing: Listing
    bid: Side
    ask: Side | None
    trade: int
    generation: int
    ref: str
    proof: str = "synthetic-v1"
    independent: bool = True
    normal_open: bool = True
    error: int = 0
    authenticated: bool = True
    session: str = "fixture"
    source: str = "synthetic"
    capability: str = "synthetic-v1"
    sequence: int | None = None


def example(at, ask=10100, listing=None, generation=1):
    r = listing or Listing("Lotus", "NSE_EQ|LOT", "NSE", 5, "Industry", "LOT")
    return Quote(
        r, Side(ask - r.tick, 50, at, at + 1), Side(ask, 20, at, at + 1), at, generation, f"{r.key}-{at}-{generation}"
    )


def _validate(q, listing, now, generation, size, *, entry, session):
    listing.validate()
    require(q.listing == listing and q.ref and q.session == session and session, "identity/session")
    require(q.normal_open is True and q.authenticated is True and q.independent is True, "unverified protective reader")
    require(q.source == "synthetic" and q.proof == q.capability == "synthetic-v1", "side proof")
    require(natural(generation, 1) and natural(q.generation, 1) and q.generation == generation, "generation")
    require(natural(now) and natural(q.error) and natural(size, 1), "bad clock or quantity")

    def fresh(t):
        return natural(t) and q.error < now - t <= 10000 - q.error

    require(fresh(q.trade), "stale trade")
    if entry:
        require(q.ask is not None and listing.lot == 1 and listing.restricted is False, "entry unavailable")
    for side in [q.bid, q.ask] if entry else [q.bid]:
        require(isinstance(side, Side) and side.proof in ("direct", "attested-snapshot"), "missing side")
        require(fresh(side.at) and fresh(side.received) and side.at <= side.received, "side age")
        require(natural(side.price, 1) and side.price % listing.tick == 0 and natural(side.size, size), "depth or tick")
    if q.ask is not None:
        require(natural(q.ask.price, 1) and q.ask.price >= q.bid.price and q.ask.price % listing.tick == 0, "crossed")


def entry_batch(quotes, listings, now, generation, *, session="fixture"):
    quotes = tuple(quotes)
    listings = tuple(listings)
    expected = {r.key: r for r in listings}
    require(
        len(quotes) == len(expected) == len(listings) > 0 and {q.listing.key for q in quotes} == set(expected),
        "incomplete batch",
    )
    require(len({q.ref for q in quotes}) == len(quotes), "conflicting source")
    for q in quotes:
        _validate(q, expected[q.listing.key], now, generation, 1, entry=True, session=session)
    return {q.listing.key: q for q in quotes}


def reduction(q, held, now, generation, quantity, *, session="fixture"):
    """Only a separately verified observation scoped to the held listing."""
    _validate(q, held, now, generation, quantity, entry=False, session=session)
    return q.bid.price


def routes(quotes, fees, *, skew=250, losses=0, cap=100000):
    """Expects the entire verified entry_batch. Resolve dual listings by issuer."""
    require(natural(cap, 1) and cap <= 100000 and natural(losses), "invalid cap")
    groups = {}
    for q in quotes.values():
        charge = fees[q.listing.key]
        require(natural(charge), "fee")
        groups.setdefault(q.listing.issuer, []).append(
            (q.ask.price + charge, -q.ask.size, q.listing.venue, q.listing.key, q)
        )
    chosen = {}
    for issuer, rows in groups.items():
        times = [row[-1].ask.at for row in rows]
        require(len({r[-1].listing.isin for r in rows}) == 1, "ambiguous issuer")
        if max(times) - min(times) <= skew and min(rows)[0] + losses <= cap:
            chosen[issuer] = min(rows)[-1]
    return chosen


def shortlist(facts, history, cutoff, limit):
    """Twenty complete prior sessions per listing. Dated exclusions stay visible."""
    require(natural(limit, 1) and limit <= 200, "unsupported universe")
    good = []
    exclusions = {}
    for key, record in asof(facts, cutoff).items():
        r = record.value
        r.validate()
        require(key == r.key, "conflicting key")
        past = sorted((f for f in history.get(key, []) if known(f, cutoff)), key=lambda x: x.key)
        past = list(asof(past, cutoff).values())[-20:]
        if r.restricted is not False or r.lot != 1:
            exclusions[key] = "restricted series or lot"
        elif len(past) != 20 or any(
            len(f.value) != 5 or not all(natural(v) for v in f.value) or min(f.value[0], f.value[1], f.value[3]) <= 0
            for f in past
        ):
            exclusions[key] = "incomplete history"
        else:
            # rupee value, positive-volume minutes, spread, depth and gap
            t, m, s, d, g = [median(x) for x in zip(*(f.value for f in past), strict=True)]
            good.append((-t, -m, s, -d, g, key))
    ordered = [x[-1] for x in sorted(good)]
    exclusions.update(dict.fromkeys(ordered[limit:], "capacity"))
    return ordered[:limit], exclusions


def capacity(names, *, delay_ms=0, other=0, reserve=20, burst=3, minute_other=0):
    """Legacy request arithmetic only. A fit is not proof of entitlement."""
    require(
        natural(names, 1)
        and names <= 200
        and all(natural(x) for x in (delay_ms, other, reserve, burst, minute_other))
        and reserve > 0,
        "quota unknown",
    )
    requests = 2 * names + 7
    elapsed = 350 * ceil(requests / 3) + delay_ms
    return dict(
        names=names,
        requests=requests,
        elapsed_ms=elapsed,
        fits=elapsed < 30000
        and elapsed + 6000 < 45000
        and requests * 6 + other + reserve <= 2000
        and requests + minute_other + reserve <= 500
        and burst + reserve <= 50,
    )


class Quota:
    """Share a single instance per simulated account. Reserve every window."""

    def __init__(self, limits=(50, 500, 2000), protected=(5, 20, 60)):
        from threading import Lock

        self.lock = Lock()
        self.history = []
        self.windows = tuple(zip((1000, 60000, 1800000), limits, protected, strict=True))
        require(all(natural(r, 1) and natural(n, r + 1) for _, n, r in self.windows), "quota unknown")

    def take(self, now, count, protect=False):
        with self.lock:
            require(natural(now) and natural(count, 1) and type(protect) is bool, "quota input")
            require(not self.history or now >= self.history[-1][0], "clock reversed")
            self.history = [(t, n) for t, n in self.history if now - t < 1800000]
            if any(
                count + sum(n for t, n in self.history if now - t < w) > limit - (0 if protect else reserve)
                for w, limit, reserve in self.windows
            ):
                return False
            self.history.append((now, count))
            return True
