"""Offline safety checks for the fixed one-share control. No discovery, routing or orders."""

from copy import deepcopy
from dataclasses import dataclass
from datetime import date

from research_backend.app.replay.venues import INDIA, Session
from scripts import india_book as ledger

CAP_PAISE = 100_000


@dataclass(frozen=True)
class Listing:
    day: date
    issuer: str
    isin: str
    venue: str
    symbol: str
    series: str
    lot: int
    tick: int
    liquid: bool
    actions_verified: bool

    @property
    def key(self):
        return self.venue + "_EQ|" + self.isin


def membership(rows, day, venue, expected):
    """Validate the supplied dated control against an independently permitted map."""
    if venue not in INDIA or len(rows) != 10 or len(expected) != 10:
        raise ValueError("incomplete control")
    index = {r.symbol: r for r in rows}
    if (
        set(index) != set(ledger.LISTINGS)
        or index != expected
        or len({r.issuer for r in rows}) != 10
        or any(
            r.day != day
            or r.venue != venue
            or r.series != "EQ"
            or type(r.lot) is not int
            or r.lot != 1
            or type(r.tick) is not int
            or r.tick <= 0
            or r.actions_verified is not True
            or r.liquid is not True
            or not r.issuer.strip()
            or ledger.LISTINGS[r.symbol] != r.isin
            for r in rows
        )
    ):
        raise ValueError("membership mismatch")
    return index


def side(session: Session, row, now, field, *, since):
    """Require an explicit timestamp and depth for the requested side. Never substitute last trade."""
    if (
        field not in ("bid", "ask")
        or not isinstance(row, dict)
        or session.venue not in INDIA
        or type(now) is not int
        or session.status(now, warn_ms=0) != "ACTIVE"
        or ledger.LISTINGS.get(session.symbol) is None
        or session.mapping != session.venue + "_EQ|" + ledger.LISTINGS[session.symbol]
        or (row.get("venue"), row.get("listing"), row.get("symbol"), row.get("source"), row.get("generation"))
        != (session.venue, session.mapping, session.symbol, session.source, session.generation)
        or type(row.get("generation")) is not int
    ):
        return None
    price, depth, stamp, received = (row.get(k) for k in (field, field + "_size", field + "_ms", "received_ms"))
    if (
        not all(type(x) is int for x in (price, depth, stamp, received, since))
        or min(price, depth) < 1
        or not max(session.open_ms, since) <= stamp <= received <= now
        or now - stamp > 10000
    ):
        return None
    # A missing or older opposite quote cannot delay protection. A simultaneous
    # crossed market contradicts the executable price on the same receipt.
    if (
        row.get("ask_ms") == row.get("bid_ms")
        and type(row.get("ask")) is int
        and type(row.get("bid")) is int
        and 0 < row["ask"] < row["bid"]
    ):
        return None
    return price, stamp


def protect(book, session, row, now, *, authorized):
    """Rehearse a single held listing on a copy. Historical two-sided replay stays frozen."""
    result = deepcopy(book)
    ledger.validate(result)
    day = date.fromisoformat(result["day"])
    start = ledger.opening(day)
    for trade in result["trades"]:
        if trade["closed_ms"] is not None or trade["symbol"] != session.symbol or trade["due_ms"] > now:
            continue
        if (
            authorized is not True
            or session.venue != result["venue"]
            or now < result["updated_ms"]
            or (session.open_ms, session.close_ms) != (start, start + 375 * ledger.MINUTE)
        ):
            return result, "UNRESOLVED"
        bid = side(session, row, now, "bid", since=trade["due_ms"])
        if not bid:
            return result, "DUE_UNPRICED"
        price, stamp = bid
        ledger.close(session.venue, trade, stamp, price)
        trade.update(exit_received_ms=row["received_ms"], exit_posted_ms=now)
        result["updated_ms"] = now
        ledger.validate(result)
        return result, "CLOSED"
    return result, "NO_DUE_MATCH"


def cost(venue, buy, sell):
    if venue not in INDIA or any(type(p) is not int or p <= 0 for p in (buy, sell)):
        raise ValueError("unverified price")
    return ledger.net(venue, buy, sell)[1]


def screen(book, session, row, now, *, cohort, approved, decision):
    """Repeat at screening, reservation and fill. Passing never grants admission."""
    ledger.validate(deepcopy(book))
    start = ledger.opening(date.fromisoformat(book["day"]))
    if (
        decision not in ledger.pending_signals(book)
        or (session.open_ms, session.close_ms) != (start, start + 375 * ledger.MINUTE)
        or approved is not True
        or session.venue != book["venue"]
        or session.symbol != decision["symbol"]
        or session.symbol not in cohort
        or book["day"] != str(ledger._day(now))
        or decision["state"] != "PENDING"
        or now < book["updated_ms"]
        or not decision["at"] < now < min(decision["expiry"], decision["due"])
    ):
        return "PAUSED"
    listing = cohort[session.symbol]
    membership(list(cohort.values()), ledger._day(now), session.venue, cohort)
    if listing.key != session.mapping or session.issuer != listing.issuer:
        return "IDENTITY"
    trades = book["trades"]
    if ledger.reserved(book) or book.get("carry"):
        return "OCCUPIED"
    if any(t["realized"] > 0 for t in trades):
        return "WIN_LOCK"
    if len(trades) >= 3:
        return "ATTEMPTS"
    if any(t["symbol"] == session.symbol for t in trades):
        return "REPEAT"
    if any(now - max(t["closed_ms"], t.get("exit_posted_ms", 0)) < ledger.MINUTE for t in trades):
        return "COOLDOWN"
    bid, ask = (side(session, row, now, f, since=decision["at"] + 1) for f in ("bid", "ask"))
    trade = row.get("trade_ms") if isinstance(row, dict) else None
    if (
        not bid
        or not ask
        or not 0 < bid[0] <= ask[0]
        or type(trade) is not int
        or not decision["at"] < trade <= min(bid[1], ask[1])
        or now - trade > 10000
        or bid[0] % listing.tick
        or ask[0] % listing.tick
    ):
        return "UNPRICED"
    losses = sum(max(0, -t["realized"]) for t in trades)
    price = ask[0]
    return "COST_LIMIT" if losses + price + cost(session.venue, price, price) > CAP_PAISE else "RECHECK"


def compare(left, right, now, *, expected_exit):
    """Display-only comparison using a common exit scenario. No venue budget transfers."""
    a, b = left[0], right[0]
    if (
        {a.venue, b.venue} != set(INDIA)
        or a.issuer != b.issuer
        or a.symbol != b.symbol
        or a.calendar != b.calendar
        or (a.open_ms, a.close_ms) != (b.open_ms, b.close_ms)
    ):
        return None
    result, stamps = {}, set()
    for session, row in (left, right):
        ask = side(session, row, now, "ask", since=session.open_ms)
        if not ask:
            return None
        price, stamp = ask
        stamps.add(stamp)
        result[session.venue] = expected_exit - price - cost(session.venue, price, expected_exit)
    return result if len(stamps) == 1 else None
