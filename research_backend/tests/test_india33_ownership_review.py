"""Regression cases for pending entrant and final post-fee exposure."""

from dataclasses import replace

from research_backend.app.india33.ownership import Member, rebalance


def test_pending_entrant_is_reserved_until_verified_cancellation():
    pending = Member("X", "A", 0.70, 0, pending=100)
    report = rebalance([pending], 10000, 1000)
    assert report["weights"]["X"] == 100 and report["desired"]["X"] == 0
    assert report["gross_bp"] == 100 and report["cash_bp"] == 9900
    assert report["cancellations"] == {"X": 100} and report["additions"] == {}
    incumbent = Member("Y", "B", 0.65, 200)
    fresh = replace(pending, score=0.99)
    for rows in ([fresh, incumbent], [incumbent, fresh]):
        report = rebalance(rows, 9800, 400)
        assert report["weights"] == {"Y": 500, "X": 100}
        assert report["cancellations"] == {}


def test_fee_drift_creates_trim_without_releasing_exposure():
    held = Member("X", "A", 0.9, 500)
    report = rebalance([held], 9499, 1000, prior_fees_bp=1)
    assert report["breach"] and report["frozen"]
    assert report["weights"] == {"X": 500}
    assert report["sales"] == report["reduction_review"] == {"X": 1}
    blocked = rebalance([held], 9499, None, prior_fees_bp=1)
    assert blocked["sales"] == {} and blocked["reduction_review"] == {"X": 1}
    holdings = [replace(held, issuer=str(i), held=400) for i in range(5)]
    sector = rebalance(holdings, 7999, None, prior_fees_bp=1)
    assert sum(sector["reduction_review"].values()) == 1
