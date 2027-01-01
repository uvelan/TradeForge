"""Offline checks against the incumbent one-share ledger. No quote source or writer."""

import json
from datetime import date
from types import SimpleNamespace

import pytest

from research_backend.app.policy_bounds import india as bounds
from research_backend.app.replay.venues import Session


@pytest.fixture
def control(monkeypatch, tmp_path):
    monkeypatch.setenv("TRADEFORGE_STORAGE", str(tmp_path))
    monkeypatch.setenv("TRADEFORGE_DATA_DIR", str(tmp_path / "research"))
    from scripts import india_protection as native

    return native


DAY = date(2025, 1, 2)
SYMBOL = "ITC"


def sample(native, venue="NSE", *, day=DAY, delay=0):
    ledger = native.ledger
    start = ledger.opening(day)
    end = start + 375 * 60000
    boundary = start + 101 * 60000
    cohort = {
        symbol: native.Listing(day, "issuer-" + symbol, isin, venue, symbol, "EQ", 1, 1, True, True)
        for symbol, isin in ledger.LISTINGS.items()
    }
    listing = cohort[SYMBOL]
    session = Session(venue, "test", 1, SYMBOL, listing.key, listing.issuer, "day", start, end, True, end)
    book = ledger.empty(SimpleNamespace(venue=venue, info={}), day)
    book["updated_ms"] = boundary + delay
    book["decisions"]["100:" + SYMBOL] = dict(
        symbol=SYMBOL, at=boundary + delay, score=1, expiry=boundary + 60000, due=boundary + 15 * 60000, state="PENDING"
    )
    return book, session, cohort


def head(book, **changes):
    fields = dict(
        venue=book["venue"],
        book=json.dumps(book).encode(),
        minute=100,
        symbol=SYMBOL,
        shares=1,
        ceiling_paise=100_000,
        carried_loss_paise=0,
        extra_reserve_paise=0,
        historically_approved=True,
        halted=False,
        pending_order=False,
        reconciled=True,
        complete_tape=True,
    )
    return bounds.CampaignHead(**(fields | changes))


def quote(session, at, ask=50000, **changes):
    fields = dict(
        venue=session.venue,
        symbol=SYMBOL,
        source=session.source,
        listing=session.mapping,
        generation=1,
        checked_ms=at,
        received_ms=at,
        trade_ms=at,
        bid=ask - 1,
        ask=ask,
        bid_size=1,
        ask_size=1,
        bid_ms=at,
        ask_ms=at,
    )
    return bounds.Quote(**(fields | changes))


def replay(control, fixture, *tape, **changes):
    book, session, cohort = fixture
    sample_head = head(book, **changes)
    status = bounds.campaign(sample_head, session, tape, cohort=cohort, native=control)
    assert json.loads(sample_head.book) == book
    return status


def fill(native, book, symbol, minute, sell):
    ledger = native.ledger
    at = ledger.opening(date.fromisoformat(book["day"])) + (minute + 1) * 60000
    decision = dict(at=at, due=at + 15 * 60000, score=1, state="FILLED", symbol=symbol)
    book["decisions"][f"{minute}:{symbol}"] = decision
    trade = ledger.enter(symbol, decision, at + 1, 50000)
    book["trades"].append(trade)
    if sell is not None:
        ledger.close(book["venue"], trade, decision["due"], sell)
    return trade


@pytest.mark.parametrize("venue", ["NSE", "BSE"])
def test_native_cost_and_losses_remain_separate(control, venue):
    fixture = sample(control, venue)
    book, session, _ = fixture
    now = book["updated_ms"] + 1
    limit = max(p for p in range(99000, 100001) if p + control.cost(venue, p, p) <= 100000)
    first = quote(session, now, limit)
    assert replay(control, fixture, first) == "RECHECK"
    assert replay(control, fixture, quote(session, now, limit + 1), quote(session, now + 1)) == "COST_LIMIT"
    assert replay(control, fixture, first, carried_loss_paise=2) == "COST_LIMIT"
    assert replay(control, fixture, first, extra_reserve_paise=2) == "COST_LIMIT"
    assert replay(control, fixture, first, ceiling_paise=99990) == "COST_LIMIT"
    for change in (
        dict(halted=True),
        dict(historically_approved=False),
        dict(shares=2),
        dict(reconciled=False),
        dict(complete_tape=False),
    ):
        assert replay(control, fixture, first, **change) == "PAUSED"
    assert replay(control, fixture, first, pending_order=True) == "OCCUPIED"
    with pytest.raises(ValueError):
        head(book, ceiling_paise=100001)
    with pytest.raises(ValueError):
        head(book, shares=True)


def test_clock_first_eligible_quote_and_unpriced_legs(control):
    fixture = sample(control, delay=44000)
    book, session, _ = fixture
    at = book["updated_ms"]
    assert replay(control, fixture, quote(session, at)) == "PAUSED"
    assert (
        replay(control, fixture, quote(session, at, checked_ms=at + 1), quote(session, at + 1, checked_ms=at + 10001))
        == "RECHECK"
    )
    assert replay(control, fixture, quote(session, at + 1, checked_ms=at + 10002)) == "UNPRICED"
    for field in ("ask_ms", "bid_ms"):
        assert replay(control, fixture, quote(session, at + 1, **{field: None})) == "UNPRICED"
    assert replay(control, fixture, quote(session, at + 16000)) == "PAUSED"
    assert replay(control, fixture, quote(session, at + 2), quote(session, at + 1)) == "PAUSED"
    assert replay(control, fixture, quote(session, at + 2, generation=2)) == "PAUSED"
    book["decisions"]["100:" + SYMBOL]["due"] += 44000
    with pytest.raises(ValueError):
        replay(control, fixture, quote(session, at + 2))


def test_native_attempts_locks_and_unresolved_protection(control):
    fixture = sample(control)
    book, session, _ = fixture
    now = book["updated_ms"] + 1
    tick = quote(session, now)
    trade = fill(control, book, "LT", 30, None)
    assert trade["due_ms"] < now and replay(control, fixture, tick, halted=True) == "PAUSED"
    assert replay(control, fixture, tick) == "OCCUPIED" and trade["closed_ms"] is None
    control.ledger.close("NSE", trade, trade["due_ms"], 50000)
    trade["exit_posted_ms"] = now - 59999
    assert replay(control, fixture, tick) == "COOLDOWN"
    trade["exit_posted_ms"] -= 1
    assert replay(control, fixture, tick) == "RECHECK"
    trade.pop("exit_posted_ms")
    fill(control, book, SYMBOL, 50, 50000)
    assert replay(control, fixture, tick) == "REPEAT"
    last = fill(control, book, "SBIN", 70, 50000)
    assert replay(control, fixture, tick) == "ATTEMPTS"
    control.ledger.close("NSE", last, last["due_ms"], 51000)
    assert replay(control, fixture, tick) == "WIN_LOCK"


def test_ownership_retains_urgent_alert_and_never_rounds_to_exit():
    holding = bounds.Holding(
        as_of_ms=10,
        expires_ms=20,
        shares=7,
        settled=6,
        pledged=1,
        eligible=5,
        lot=2,
        price_paise=100,
        target_paise=250,
        fees_paise=10,
    )

    def reduction(**changes):
        return bounds.partial_reduction(holding.model_copy(update=changes), 10, urgent=True)

    assert reduction() == (4, True)
    assert reduction(price_paise=30) == (0, True)
    assert reduction(eligible=0) == (0, True)
    assert reduction(pledged=5) == (0, True)
    assert reduction(fees_paise=400) == (0, True)
    assert reduction(shares=4, settled=4, pledged=0, eligible=4, target_paise=0) == (2, True)
    for size in (0, 1):
        assert reduction(shares=size, settled=size, pledged=0, eligible=size, lot=1, target_paise=0) == (0, True)
    assert bounds.partial_reduction(None, 10, urgent=True) == (0, True)
    assert bounds.partial_reduction(holding, 20, urgent=True) == (0, True)


def test_one_issuer_across_listings_and_horizons():
    existing = bounds.Exposure(
        reference="old",
        venue="NSE",
        horizon="swing",
        issuer="one",
        isin="A",
        sector="tech",
        paise_including_fees=501,
        pending=False,
    )
    idea = existing.model_copy(update=dict(reference="new", venue="BSE", horizon="ownership", pending=True))

    def compare(row, **limits):
        return bounds.concentration((row,), idea, **(dict(issuer=1002, sector=1002, portfolio=1002) | limits))

    assert compare(existing) == "UNFUNDED"
    assert compare(existing.model_copy(update=dict(pending=True))) == "DUPLICATE"
    assert compare(existing.model_copy(update=dict(issuer="other"))) == "UNRESOLVED"
    for key in ("issuer", "sector", "portfolio"):
        assert compare(existing, **{key: 1001}) == "LIMIT"


def test_rollover_retains_losses_and_never_reinvests(control):
    book, _, _ = sample(control)
    book["decisions"].clear()
    loss = fill(control, book, "LT", 30, 49000)
    fill(control, book, "SBIN", 50, 55000)
    old = head(book, carried_loss_paise=123, extra_reserve_paise=1)
    later, _, _ = sample(control, day=date(2025, 1, 3))
    new = head(later, carried_loss_paise=123 - loss["realized"], extra_reserve_paise=1)
    bounds.verify_rollover(old, new, native=control)
    for change in (dict(venue="BSE"), dict(carried_loss_paise=0), dict(extra_reserve_paise=0)):
        with pytest.raises(ValueError):
            bounds.verify_rollover(old, new.model_copy(update=change), native=control)
    with pytest.raises(ValueError):
        bounds.verify_rollover(old.model_copy(update={"halted": True}), new, native=control)


def test_competing_candidate_and_duplicate_ledger_key(control):
    fixture = sample(control)
    book, session, _ = fixture
    now = book["updated_ms"] + 1
    book["decisions"]["100:LT"] = dict(book["decisions"]["100:" + SYMBOL], symbol="LT")
    assert replay(control, fixture, quote(session, now)) == "COMPETING"
    with pytest.raises(ValueError):
        bounds.campaign(
            head(book).model_copy(update={"book": b'{"venue":"NSE","venue":"BSE"}'}),
            session,
            (),
            cohort={},
            native=control,
        )


@pytest.mark.parametrize("shares,expected", [(3, 0), (4, 2), (5, 2)])
def test_preserve_at_least_one_whole_lot(shares, expected):
    held = bounds.Holding(
        as_of_ms=1,
        expires_ms=10,
        shares=shares,
        settled=shares,
        pledged=0,
        eligible=shares,
        lot=2,
        price_paise=100,
        target_paise=1,
        fees_paise=1,
    )
    assert bounds.partial_reduction(held, 3, urgent=False) == (expected, False)
