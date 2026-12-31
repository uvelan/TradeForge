"""Fabricated sides and times on the unchanged control. No quote subscription."""

from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest

from research_backend.app.replay.venues import Session
from scripts import india_book as book
from scripts import india_protection as rules

DAY = date(2025, 1, 2)
START = book.opening(DAY)
AT = START + 101 * 60000
NOW = AT + 1000
DUE = AT + 15 * 60000
SYMBOL = next(iter(book.LISTINGS))


def source(venue="NSE"):
    return Session(
        venue,
        "test",
        1,
        SYMBOL,
        venue + "_EQ|" + book.LISTINGS[SYMBOL],
        "issuer-" + SYMBOL,
        "day",
        START,
        START + 375 * 60000,
        True,
        START + 375 * 60000,
    )


def prices(t, venue="NSE", ask=50000):
    return dict(
        venue=venue,
        listing=source(venue).mapping,
        symbol=SYMBOL,
        source="test",
        generation=1,
        received_ms=t,
        bid_ms=t,
        ask_ms=t,
        trade_ms=t,
        bid=ask - 1,
        bid_size=1,
        ask=ask,
        ask_size=1,
    )


def control():
    return {
        symbol: rules.Listing(DAY, "issuer-" + symbol, isin, "NSE", symbol, "EQ", 1, 1, True, True)
        for symbol, isin in book.LISTINGS.items()
    }


def sample(held=False):
    b = book.empty(SimpleNamespace(venue="NSE", info={}), DAY)
    d = dict(at=AT, due=DUE, expiry=AT + 60000, symbol=SYMBOL, state="PENDING", score=1)
    b["decisions"]["100:" + SYMBOL] = d
    b["updated_ms"] = AT
    if held:
        b["trades"].append(book.enter(SYMBOL, d, NOW, 50000))
        b["updated_ms"] = NOW
        d["state"] = "FILLED"
    return b, d


def test_missing_ask_and_peers_do_not_delay_exit():
    b, _ = sample(True)
    row = prices(DUE)
    del row["ask"]
    reduced, status = rules.protect(b, source(), row, DUE, authorized=True)
    assert status == "CLOSED" and reduced["trades"][0]["sell"] == 49999
    assert reduced["trades"][0]["realized"] == book.net("NSE", 50000, 49999)[0]
    assert book.reserved(b) == 50000 and book.reserved(reduced) == 0
    assert rules.protect(b, source(), row, DUE, authorized=False)[1] == "UNRESOLVED"


@pytest.mark.parametrize(
    "change",
    [
        dict(bid=None),
        dict(bid=50001),
        dict(bid_ms=DUE - 1),
        dict(bid_ms=None),
        dict(bid_size=0),
        dict(listing="other"),
        dict(received_ms=DUE + 1),
        dict(venue="BSE"),
        dict(symbol="other"),
        dict(generation=True),
    ],
)
def test_fresh_trade_cannot_replace_executable_side(change):
    b, _ = sample(True)
    assert rules.protect(b, source(), dict(prices(DUE), **change), DUE, authorized=True) == (b, "DUE_UNPRICED")
    delayed = dict(prices(DUE), trade_ms=DUE + 10001, received_ms=DUE + 10001)
    assert rules.protect(b, source(), delayed, DUE + 10001, authorized=True) == (b, "DUE_UNPRICED")


def test_membership():
    expected = control()
    rows = list(expected.values())
    assert rules.membership(rows, DAY, "NSE", expected) == expected
    for group in [
        rows[:-1],
        rows + [rows[0]],
        rows[:-1] + [rows[0]],
        rows[:-1] + [replace(rows[-1], day=date(2024, 1, 2))],
    ]:
        with pytest.raises(ValueError):
            rules.membership(group, DAY, "NSE", expected)


def test_fee_and_losses_at_each_recheck():
    b, d = sample()

    def check(price):
        return rules.screen(b, source(), prices(NOW, ask=price), NOW, cohort=control(), approved=True, decision=d)

    at = max(p for p in range(99000, 100001) if p + rules.cost("NSE", p, p) <= 100000)
    assert check(at) == "RECHECK" and check(at + 1) == "COST_LIMIT"
    assert (
        rules.screen(
            b, source(), prices(NOW), NOW, cohort=control(), approved=True, decision=dict(d, expiry=NOW + 100000)
        )
        == "PAUSED"
    )

    def add(symbol, minute, sell):
        tick = START + (minute + 1) * 60000
        filled = dict(d, state="FILLED", symbol=symbol, at=tick, due=tick + 15 * 60000)
        b["decisions"][f"{minute}:{symbol}"] = filled
        t = book.enter(symbol, filled, tick + 10, 50000)
        book.close("NSE", t, filled["due"], sell)
        b["trades"].append(t)

    names = list(book.LISTINGS)
    add(names[1], 30, 50000)
    assert check(at) == "COST_LIMIT"
    add(SYMBOL, 50, 50000)
    assert check(at) == "REPEAT"
    add(names[2], 70, 50000)
    assert check(at) == "ATTEMPTS"
    trade = b["trades"][-1]
    book.close("NSE", trade, trade["due_ms"], 51000)
    assert check(at) == "WIN_LOCK"


def test_synchronized_alternatives_only(monkeypatch):
    a, b = (source(), prices(NOW)), (source("BSE"), prices(NOW, "BSE", 49900))
    result = rules.compare(a, b, NOW, expected_exit=50100)
    assert result["BSE"] > result["NSE"]
    b[1]["ask"] = 50100
    result = rules.compare(a, b, NOW, expected_exit=50100)
    assert result["BSE"] < result["NSE"]
    monkeypatch.setattr(rules, "cost", lambda v, b, s: 200 if v == "NSE" else 1)
    result = rules.compare(a, b, NOW, expected_exit=50100)
    assert result["BSE"] > result["NSE"]
    b[1]["ask_ms"] -= 1
    assert rules.compare(a, b, NOW, expected_exit=50100) is None
    assert rules.compare(a, (b[0], None), NOW, expected_exit=50100) is None
