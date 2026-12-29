"""Only synthetic prices, in-memory native paper records and isolated temporary ledgers."""

from dataclasses import asdict, replace
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from research_backend.app import agent_charges, paper_budget, paper_ledger, paper_session
from research_backend.app.replay.venues import (
    Mark,
    Session,
    desk,
    diagnostic,
    interpret,
    issuer_warnings,
    post_window,
    price,
)
from scripts import india_book, india_paper, india_signals

DAY = date(2025, 1, 6)
NEXT = DAY + timedelta(days=1)
OPEN = india_signals.opening(DAY)
SIGNAL = OPEN + 31 * 60_000
DUE = SIGNAL + 15 * 60_000
END = OPEN + 375 * 60_000
LATER = india_signals.opening(NEXT) + 1000
SYMBOL = next(iter(india_book.LISTINGS))
ISSUER = india_book.LISTINGS[SYMBOL]


def model_book(venue, score=2):
    model = SimpleNamespace(
        venue=venue,
        through="2024-01-01",
        info={"sha256": "synthetic-" + venue},
        score=lambda *_: {30: score},
        threshold=2,
    )
    book = india_book.empty(model, DAY)
    india_book.scan(book, model, DAY, 30, ({}, {(venue, SYMBOL): object()}), SIGNAL)
    return model, book


def observation(venue, t):
    return {SYMBOL: dict(venue=venue, symbol=SYMBOL, observed=t, trade_ms=t, bid=100_000, ask=100_010)}


def session(venue):
    return Session(
        venue,
        "demo",
        1,
        SYMBOL if venue != "FX" else "PAIR",
        "map",
        None if venue == "FX" else ISSUER,
        "verified",
        OPEN,
        END,
        True,
        END,
    )


@pytest.mark.parametrize("venue", india_signals.VENUES)
def test_opposite_pass_semantics_and_candidate_expiry(venue):
    _, book = model_book(venue, 1)
    (decision,) = book["decisions"].values()
    assert decision["state"] == "PASS"
    fx = interpret("FX", "PASS", SIGNAL, decision["expiry"])
    india = interpret(venue, decision["state"], SIGNAL, decision["expiry"])
    assert fx.meaning == "FURTHER_CHECKS" and india.meaning == "BELOW_THRESHOLD"
    assert not fx.order_authority and not india.order_authority
    india_book.advance(book, observation(venue, SIGNAL + 1), SIGNAL + 1, market_open=True)
    assert not book["trades"]
    _, candidate = model_book(venue)
    (pending,) = candidate["decisions"].values()
    until = pending["expiry"]
    assert interpret(venue, pending["state"], until - 1, until).meaning == "WAIT_QUOTE"
    assert interpret(venue, pending["state"], until, until).meaning == "EXPIRED"
    india_book.advance(candidate, observation(venue, until), until, market_open=True)
    assert not candidate["trades"] and pending["state"] == "BLOCKED"
    assert interpret("FX", "PASS", SIGNAL, None).meaning == "UNKNOWN"
    assert interpret("FX", "PASS", until, until).meaning == "EXPIRED"


@pytest.mark.parametrize("venue", ("FX", "NSE", "BSE"))
def test_quote_binding_expiry_and_side(venue):
    source = session(venue)
    mark = Mark(source, DUE, DUE + 1, 100, 103, DUE)
    for side, direction in (("BUY", 1), ("SELL", -1)):
        assert price(source, mark, DUE + 1, side) == paper_budget.executable(mark, direction, 0)
    assert source.status(END - 1, warn_ms=1) == "RENEW_SOON"
    assert source.status(END, warn_ms=1) == "RENEW_REQUIRED"
    assert replace(source, authenticated=False).status(DUE, warn_ms=1) == "RENEW_REQUIRED"
    assert replace(source, expires_ms=None).status(DUE, warn_ms=1) == "RENEW_REQUIRED"
    assert replace(source, calendar="").status(DUE, warn_ms=1) == "UNKNOWN"
    for changes in (
        dict(mapping="other"),
        dict(generation=2),
        dict(source="other"),
        dict(symbol="other"),
        dict(issuer="other"),
        dict(calendar="stale"),
    ):
        assert price(replace(source, **changes), mark, DUE + 1, "SELL") is None
    assert price(source, mark, DUE + 10_000, "SELL") == 100
    assert price(source, mark, DUE + 10_001, "SELL") is None
    assert price(source, mark, DUE + 1, "SELL", due_ms=DUE + 1) is None
    assert price(source, None, DUE + 1, "SELL") is None


def test_independent_diagnostics_warn_on_issuer_without_sharing_balance():
    views = []
    for venue in india_signals.VENUES:
        _, book = model_book(venue)
        india_book.advance(book, observation(venue, SIGNAL + 1), SIGNAL + 1, market_open=True)
        views.append(diagnostic(book, SIGNAL + 1, ledger=india_book))
    assert issuer_warnings(*views) == (ISSUER,)
    assert [v.reserved_paise for v in views] == [100_010, 100_010]
    assert all(v.net_paise is None for v in views)
    assert india_book.net("NSE", 100_010, 101_000) != india_book.net("BSE", 100_010, 101_000)


def test_native_shared_cash_and_fx_comparisons_are_separate():
    fx, india = paper_session.SUPERVISED

    def state(pool, currency):
        return paper_ledger._initial(dict(portfolio=pool, currency=currency, capital=1_000_000), OPEN)

    cash = state(india, "INR")
    for venue in india_signals.VENUES:
        cash["positions"][venue] = dict(item=dict(venue=venue, currency="INR"), unpriced=venue == "BSE")
    report = desk(cash)
    assert report.positions == 2 and report.unpriced == 1 and report.cash == 1_000_000
    assert desk(state(fx, "USD")).currency == "USD"
    comparison = state("fx_comparison_A", "USD")
    assert len({desk(comparison, family=name).pool for name in ("Original", "V3")}) == 2
    with pytest.raises(ValueError):
        desk(comparison)
    with pytest.raises(ValueError):
        desk(state(india, "USD"))
    cash["positions"]["NSE"]["item"]["venue"] = "FX"
    with pytest.raises(ValueError):
        desk(cash)


@pytest.mark.parametrize("venue", india_signals.VENUES)
def test_native_bid_missing_unpriced_rollover_and_exactly_one_late_settlement(tmp_path, venue):
    model, book = model_book(venue)
    india_book.advance(book, observation(venue, SIGNAL + 1), SIGNAL + 1, market_open=True)
    india_book.advance(book, {}, DUE, market_open=True)
    india_book.advance(book, {}, END, market_open=False)
    deadline = diagnostic(book, END, ledger=india_book)
    pin = india_book.digest(asdict(deadline))
    assert len(deadline.due_unpriced) == 1 and deadline.net_paise is None
    path = tmp_path / f"{venue}-state.json"
    india_paper.write(path, book)
    # An executable next-day quote cannot prove yesterday's sale.
    unresolved = india_paper.load_book(tmp_path, model, NEXT)
    india_book.advance(unresolved, observation(venue, LATER), LATER, market_open=True)
    assert unresolved["day"] == str(DAY) and india_book.reserved(unresolved) == 100_010
    receipt = dict(
        kind="PAPER_EXIT",
        source_id="synthetic-close",
        venue=venue,
        day=str(DAY),
        model_sha256=model.info["sha256"],
        symbol=SYMBOL,
        opened_ms=SIGNAL + 1,
        closed_ms=DUE + 100,
        sell=None,
    )
    assert india_paper.reconcile(tmp_path, model, receipt, india_book.digest(receipt), LATER)
    rolled = india_paper.load_book(tmp_path, model, NEXT)
    archive = tmp_path / f"{venue}-{DAY}.json"
    original = archive.read_bytes()
    carry = diagnostic(rolled, LATER, ledger=india_book)
    assert carry.due_unpriced[0].carried and carry.reserved_paise == 100_010
    assert post_window(deadline, carry) == ()
    india_paper.write(path, rolled)
    # The verified later receipt assigns the executable bid at the original exit, never the rollover price.
    context = session(venue)
    quote = Mark(context, DUE + 100, DUE + 102, 101_000, 101_010, DUE + 99)
    bid = price(context, quote, DUE + 103, "SELL", due_ms=DUE)
    assert bid == 101_000
    priced = dict(receipt, sell=bid, source_id="synthetic-priced")
    for offset, applied in ((1, True), (2, False)):
        assert india_paper.reconcile(tmp_path, model, priced, india_book.digest(priced), LATER + offset) is applied
    final = diagnostic(india_paper.load_book(tmp_path, model, NEXT), LATER + 2, ledger=india_book)
    (late,) = post_window(deadline, final)
    assert late.recorded_ms == LATER + 1 and late.closed_ms == DUE + 100
    fees = sum(agent_charges.india(venue, 100_010, bid).values())
    assert late.fees == fees and late.net == final.net_paise == 990 - fees
    assert final.reserved_paise == 0 and archive.read_bytes() == original
    assert india_book.digest(asdict(deadline)) == pin and deadline.reserved_paise == 100_010
    with pytest.raises(ValueError):
        diagnostic(india_paper.load_book(tmp_path, model, NEXT), END, ledger=india_book)


def test_fx_missing_price_latches_unpriced_without_closing_inventory():
    fx, _ = paper_session.SUPERVISED
    initial = paper_ledger._initial(dict(portfolio=fx, currency="USD", capital=100_000, leverage=25), OPEN)
    initial["positions"]["r"] = dict(
        item=dict(currency="USD", venue="FX", scale=100_000),
        side=1,
        slippage=1,
        stop=99_900,
        lots=[[100_000, 1000]],
        quote=dict(bid=99_998, ask=100_000),
        fee_per_side=4,
        unpriced=False,
    )
    state, receipt = paper_ledger._transition(initial, "UNPRICE", dict(reservation="r"), DUE, {})
    assert receipt["status"] == "UNPRICED" and state["risk_held"] == 105
    assert desk(state).positions == desk(state).unpriced == 1
    assert desk(state).cash == initial["cash"] and not state["episodes"]


def test_no_early_decisions_or_cross_family_aliases():
    _, candidate = model_book("NSE")
    with pytest.raises(ValueError, match="clock"):
        diagnostic(candidate, SIGNAL - 1, ledger=india_book)
    state = paper_ledger._initial(dict(portfolio="fx_comparison_L", currency="USD", capital=10_000), OPEN)
    with pytest.raises(ValueError, match="origin"):
        desk(state, family="Original")
    assert desk(state, family="V3").pool.startswith("V3/")
