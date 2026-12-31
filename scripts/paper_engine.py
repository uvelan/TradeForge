"""Synthetic-only binding for the supervised India ledger.

The exchange clock is deliberately distinct from the real heartbeat clock.
No account, profile, credentials, subscription or broker is accessed.
"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import date
from types import SimpleNamespace

from research_backend.app.replay.venues import INDIA, Session
from scripts import india_book as ledger
from scripts import india_protection as guards


@dataclass(frozen=True)
class Binding:
    source: str = "SYNTHETIC"
    version: int = 1
    enabled: bool = False
    paper_only: bool = True
    order_authority: bool = False


BINDING = Binding()
DAY = date(2025, 1, 2)
OPEN = ledger.opening(DAY)
SIGNAL = OPEN + 31 * ledger.MINUTE
SYMBOL = "INFY"


def _model(venue):
    # A deterministic score exercises the actual scan, ledger and admission
    # contract without loading operational models or claiming a strategy result.
    return SimpleNamespace(
        venue=venue, info={"id": "synthetic-control-v1"}, through="2025-01-01",
        threshold=1, score=lambda *args: {30: 1},
    )


def initial():
    return {v: ledger.empty(_model(v), DAY) for v in INDIA}


def validate(books):
    if not isinstance(books, dict) or set(books) != set(INDIA):
        raise ValueError("Missing or unexpected paper book")
    for venue, book in books.items():
        if (book["venue"] != venue or book["model"] != _model(venue).info
                or book["day"] != str(DAY) or book.get("schema") != 2):
            raise ValueError("Mismatched paper book")
        ledger.validate(book)


def flat(books):
    validate(books)
    return all(not ledger.pending_signals(b) and not ledger.reserved(b) for b in books.values())


def reject_pending(books, reason):
    validate(books)
    for b in books.values():
        for decision in ledger.pending_signals(b):
            decision.update(state="BLOCKED", reason=reason)
            b["blocked"] += 1


def _fixture(venue, stamp):
    cohort = {s: guards.Listing(DAY, s, isin, venue, s, "EQ", 1, 1, True, True)
              for s, isin in ledger.LISTINGS.items()}
    end = OPEN + 375 * ledger.MINUTE
    session = Session(venue, BINDING.source, 1, SYMBOL, cohort[SYMBOL].key, SYMBOL,
                      "fixture", OPEN, end, True, end)
    row = dict(venue=venue, source=session.source, listing=session.mapping, symbol=SYMBOL, generation=1,
               bid=9_999, ask=10_000, bid_ms=stamp, ask_ms=stamp, received_ms=stamp,
               trade_ms=stamp, bid_size=1, ask_size=1)
    return session, cohort, row


def advance(books, *, permit, fixture=_fixture):
    """Process one fabricated event per venue on a copy under the writer lease."""
    validate(books)
    updated = deepcopy(books)
    if not permit:
        reject_pending(updated, "FENCED")
    observations = {}
    for venue, b in updated.items():
        pending = ledger.pending_signals(b)
        if ledger.reserved(b):
            stamp = SIGNAL + 15 * ledger.MINUTE
        elif pending:
            stamp = SIGNAL + 1_000
        elif b["decisions"] or not permit:
            # The fixture has one causal sequence. Later pulses are heartbeats.
            continue
        else:
            stamp = SIGNAL
        session, cohort, row = fixture(venue, stamp)
        if session.source != BINDING.source or session.venue != venue:
            raise ValueError("Unexpected feed binding")
        status = session.status(stamp, warn_ms=0)
        authorized = None if status == "UNKNOWN" else status != "RENEW_REQUIRED"
        market = None if status in ("UNKNOWN", "RENEW_REQUIRED") else status == "ACTIVE"
        fresh = all(guards.side(session, row, stamp, side, since=OPEN) for side in ("ask", "bid"))
        admitted = False
        protection = None
        if ledger.reserved(b):
            updated[venue], protection = guards.protect(b, session, row, stamp, authorized=authorized)
        elif pending:
            for decision in pending:
                reason = guards.screen(
                    b, session, row, stamp, cohort=cohort, approved=permit, decision=decision,
                )
                if reason == "RECHECK":
                    # Recheck the exact sides immediately before the simulated fill.
                    quote = dict(row, observed=row["received_ms"])
                    ledger.advance(b, {SYMBOL: quote}, stamp, market_open=market)
                    admitted = decision["state"] == "FILLED"
                else:
                    decision.update(state="BLOCKED", reason=reason)
                    b["blocked"] += 1
        elif permit and market and fresh and not b["decisions"]:
            ledger.scan(b, _model(venue), DAY, 30, ({}, {(venue, SYMBOL): ()}), stamp)
            b["updated_ms"] = stamp
        observations[venue] = dict(
            market_open=market, authorized=authorized, raw_fresh=fresh,
            eligible=bool(market and fresh and permit and protection is None), admitted=admitted,
            event_ms=stamp, protection=protection, session=status,
        )
    validate(updated)
    return updated, observations
