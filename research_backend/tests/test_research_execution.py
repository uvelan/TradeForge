"""Synthetic cash quotes only. All prices and ledger deltas are integer paise."""

import pytest
from fastapi import HTTPException

from research_backend.app.markets.research_costs import ResearchTariff
from research_backend.app.markets.research_execution import Plan, Quote, rank, simulate

AT = 1_750_000_000_000
MARKET = {"venue": "NSE", "symbol": "TEST"}


def plan(**changes):
    return Plan(**(dict(**MARKET, decision_id="test", side="BUY", quantity=5, decision_ms=AT,
                        entry_until_ms=AT + 50, exit_ms=AT + 80, close_ms=AT + 100,
                        lower_paise=9000, upper_paise=11000) | changes))


def quote(ms, **changes):
    return Quote(**(dict(**MARKET, at_ms=AT + ms, bid_paise=9990, ask_paise=10000,
                         bid_qty=10, ask_qty=10, volume=1000) | changes))


def test_direction_and_short_permission_precede_one_slot_ranking():
    long = plan(score=1)
    short = plan(side="SELL", score=2, decision_id="s", short_status="ELIGIBLE")
    assumed = plan(side="SELL", score=3, decision_id="a", short_status="ASSUMED")
    forbidden = plan(side="SELL", score=4, decision_id="f")
    group = [assumed, short, forbidden, long]
    assert rank(group) == [short]
    assert rank(group, direction="LONG_ONLY") == [long]
    assert rank(group, direction="SHORT_ONLY", allow_assumed=True) == [assumed]
    assert rank([long], direction="SHORT_ONLY") == []
    assert simulate(forbidden, [], allow_assumed=True)["reason"] == "SHORT_FORBIDDEN"
    assert simulate(assumed, [])["reason"] == "SHORT_UNVERIFIED"
    result = simulate(assumed, [quote(1), quote(81)], allow_assumed=True)
    assert result["short_status"] == "ASSUMED" and result["status"] == "SETTLED"


@pytest.mark.parametrize("changes,reason", [
    ({"phase": "AUCTION"}, "MARKET_PHASE"), ({"ask_paise": 11001}, "PRICE_BAND"),
    ({"ask_paise": None}, "INVALID_QUOTE"), ({"bid_paise": 10001}, "INVALID_QUOTE"),
    ({"ask_qty": 0}, "NO_DEPTH"), ({"volume": 99}, "PARTICIPATION_LIMIT"),
])
def test_rejected_without_matching_liquidity(changes, reason):
    result = simulate(plan(), [quote(10, **changes)])
    assert (result["status"], result["reason"]) == ("REJECTED", reason)
    assert result["net_paise"] is None and result["entry"] is None


def test_latency_deadlines_and_missing_quotes_never_invent_fills():
    assert simulate(plan(), [])["reason"] == "NO_ENTRY_QUOTE"
    assert simulate(plan(latency_ms=50), [quote(50)])["reason"] == "ENTRY_LATENCY"
    assert simulate(plan(), [quote(50)])["status"] == "REJECTED"
    assert simulate(plan(slippage_bp=1), [quote(10, ask_paise=11000)])["reason"] == "PRICE_BAND"
    result = simulate(plan(latency_ms=5), [quote(4), quote(5), quote(84), quote(100)])
    assert result["events"][0]["at_ms"] == AT + 5
    assert result["status"] == "UNRESOLVED" and result["open_qty"] == 5
    assert result["exit"] is None and result["net_paise"] is None
    assert result["order_authority"] is False and result["synthetic"] is True


def test_cancel_removes_only_unfilled_entry_and_keeps_accounting():
    order = plan(cancel_ms=AT + 30)
    assert simulate(order, [quote(30)])["status"] == "CANCELLED"
    quotes = [quote(10, ask_qty=2), quote(20, volume=150), quote(30), quote(80, bid_paise=10100, ask_paise=10110)]
    result = simulate(order, quotes)
    assert result["status"] == "SETTLED"
    assert result["entered_qty"] == result["closed_qty"] == 3
    assert result["events"][2] == {"kind": "ENTRY_CANCEL", "at_ms": AT + 30, "quantity": 2}
    fills = [e for e in result["events"] if e["kind"].endswith("_FILL")]
    assert [e["quantity"] for e in fills] == [2, 1, 3]
    assert [e["price_paise"] for e in fills] == [10000, 10000, 10100]
    assert sum(e["cash_flow_paise"] for e in fills) == result["net_paise"]
    assert result["entry"]["pricing"] == "undated_portfolio_v1_estimate"


def test_stop_gap_cancels_balance_and_uses_next_available_bid_after_latency():
    quotes = [quote(5, ask_qty=2), quote(15, bid_paise=9600), quote(19, bid_paise=9500),
              quote(20, bid_paise=9400)]
    result = simulate(plan(stop_paise=9800, latency_ms=5), quotes)
    assert result["entered_qty"] == result["closed_qty"] == 2
    assert [e["kind"] for e in result["events"]] == ["ENTRY_FILL", "ENTRY_CANCEL", "STOP", "EXIT_FILL"]
    assert result["events"][-1]["price_paise"] == 9400
    assert result["net_paise"] < -1200


def test_short_forced_cover_uses_ask_and_retains_unresolved_quantity():
    short = plan(side="SELL", short_status="ELIGIBLE", force_ms=AT + 60)
    quotes = [quote(5), quote(60, ask_qty=2), quote(61, phase="HALTED")]
    result = simulate(short, quotes)
    assert result["status"] == "UNRESOLVED" and result["net_paise"] is None
    assert result["closed_qty"] == 2 and result["open_qty"] == 3
    assert result["events"][1]["kind"] == "FORCED_COVER"
    assert result["entry"]["turnover_paise"] == 49950
    assert result["exit"]["turnover_paise"] == 20000
    tariffs = [ResearchTariff(start="2025-06-01", end="2025-06-30", product="INTRADAY",
                              venue="NSE", side=side, reference="https://example.invalid/fee",
                              brokerage=1000, cap=2, exchange=0, sebi=0, stt=0, stamp=0, gst=0)
               for side in ("BUY", "SELL")]
    settled = simulate(short, [*quotes, quote(62)], tariffs)
    assert settled["status"] == "SETTLED" and settled["net_paise"] == -54
    assert settled["exit"]["fees_paise"]["brokerage"] == 2


def test_bad_quantity_mismatched_or_replayed_quotes_rejected():
    with pytest.raises(ValueError):
        plan(quantity=0)
    for quotes in ([quote(1, venue="BSE")], [quote(1), quote(1)], [quote(2), quote(1)]):
        with pytest.raises(HTTPException):
            simulate(plan(), quotes)
