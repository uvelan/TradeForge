"""Offline counterexamples, paise and UTC millisecond timestamps."""

from dataclasses import replace

import pytest

from research_backend.app.india33 import market as m
from research_backend.app.india33 import ownership as o
from research_backend.app.india33 import signals as s


def test_cutoff_and_revisions():
    first = m.Fact("rev", 10, 50, 80, 1)
    new = m.Fact("rev", 11, 90, 100, 2)
    assert m.asof([first, new], 100)["rev"].value == 10
    assert m.asof([new, first], 100, 3)["rev"].value == 11
    assert m.asof([new, first], 100, 1)["rev"].value == 10
    assert not m.asof([replace(new, published=101)], 100, 3)
    assert not m.asof([first], 79)
    with pytest.raises(ValueError):
        m.asof([first, replace(first, value=500)], 81)


def test_reduction_independent_of_batch_and_offer():
    q = m.example(1000)
    leg = q.listing
    with pytest.raises(ValueError):
        m.entry_batch((q,), (leg, replace(leg, issuer="Other", key="Other")), 1100, 1)
    no_ask = replace(q, ask=None)
    assert m.reduction(no_ask, leg, 1100, 1, 1) == q.bid.price
    for bad in (
        replace(q, bid=replace(q.bid, at=-1)),
        replace(q, bid=replace(q.bid, size=0)),
        replace(q, proof="message"),
        replace(q, generation=2),
        replace(q, trade=1500),
        replace(q, ask=replace(q.ask, price=q.bid.price - 1)),
        replace(q, independent=False),
    ):
        with pytest.raises(ValueError):
            m.reduction(bad, leg, 1100, 1, 1)
    with pytest.raises(ValueError):
        m.entry_batch((no_ask,), (leg,), 1100, 1)
    with pytest.raises(ValueError):
        m.entry_batch((q, q), (leg,), 1100, 1)


def test_swing_no_lookahead():
    trade = s.Opening(1000, 10, 2000, 9500, 10200, 10100)
    q = m.example(1010, ask=10100)
    assert trade.enter(q, q.listing, 1013, 1) == 10100
    for bad, t in [(m.example(1010, ask=10400), 1014), (m.example(1000), 1005), (m.example(1999), 2003), (q, 2000)]:
        with pytest.raises(ValueError):
            trade.enter(bad, q.listing, t, 1)
    with pytest.raises(ValueError):
        replace(trade, opening=9400).enter(q, q.listing, 1013, 1)
    assert s.trail(9800, 11000, 500, 100) == 10000
    assert s.trail(10000, 11000, 300, 100) == 10400
    assert s.trail(10400, 11000, 600, 100) == 10400


def test_capacity_and_calibration():
    assert m.capacity(200)["requests"] == 407
    assert not m.capacity(200)["fits"]
    assert not m.capacity(100, delay_ms=6000)["fits"]
    assert not m.capacity(10, other=1900)["fits"]
    assert s.calibrate({i: [1] for i in range(65)}, 1, 1, 3) is None


def test_feasible_targets():
    r = [o.Member("X", "A", 0.92, 0), o.Member("Y", "B", 0.93, 0)]
    assert o.targets(r, 10000, 1000) == o.targets(list(reversed(r)), 10000, 1000) == {"X": 500, "Y": 500}
    assert o.targets([replace(r[0], held=200), r[1]], 9800, 300) == {"X": 500, "Y": 0}
    old = [o.Member("OLD" + str(i), "A", 0.1, 500) for i in range(4)]
    plan = o.targets(old + [r[0]], 8000, 1000)
    assert plan["X"] == 0
    assert o.targets([replace(r[0], score=None, held=200), r[1]], 9800, 1000)["Y"] == 0
    assert o.targets([r[0]], 10000, 0)["X"] == 0
    assert o.targets([r[0]], 10000, 1000, fee_bp=10)["X"] < 500


def test_shortlist_cannot_treat_unknown_restriction_as_clear():
    listing = replace(m.example(1000).listing, restricted=None)
    history = {listing.key: [m.Fact(f"{i:02}", (100, 10, 3, 2, 3), i, i + 1) for i in range(20)]}
    chosen, excluded = m.shortlist([m.Fact(listing.key, listing, 1, 2)], history, 100, 10)
    assert not chosen and listing.key in excluded


def test_type_conflicts_cannot_hide_invalid_market_evidence():
    listing = m.example(1000).listing
    label = s.Label(("cell",), 1, 2, 3, 4, 5, 6)
    for valid, invalid in (
        (listing, replace(listing, restricted=0)),
        (listing, replace(listing, lot=True)),
        ((100, 10, 3, 1, 3), (100, 10, 3, True, 3)),
        (label, replace(label, executable=1)),
    ):
        first = m.Fact("sample", valid, 1, 2)
        other = replace(first, value=invalid)
        assert m.asof([first, replace(first)], 100)["sample"] == first
        for pair in ((first, other), (other, first)):
            with pytest.raises(ValueError, match="conflicting"):
                m.asof(pair, 100)
