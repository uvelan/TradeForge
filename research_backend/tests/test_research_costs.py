"""Independent synthetic tariff examples in paise. No statement evidence."""

from datetime import date

import pytest
from fastapi import HTTPException

from research_backend.app.markets.research_costs import Fill, Order, ResearchTariff, price_order


def tariff(**overrides):
    return ResearchTariff(**({
        "venue": "NSE", "product": "INTRADAY", "side": "BUY",
        "start": "2025-01-01", "end": "2025-01-31", "reference": "https://example.invalid/jan",
        "brokerage": 3000, "cap": 2000, "exchange": 307, "sebi": 10,
        "stamp": 300, "stt": 2500, "gst": 18,
    } | overrides))


def order(price=10_000, **overrides):
    return Order(**({
        "day": date(2025, 1, 31), "venue": "NSE", "product": "INTRADAY", "side": "BUY",
        "fills": [Fill(quantity=1, reference_paise=price)],
        "slippage_bp": 0, "spread_embedded": True,
    } | overrides))


def test_inclusive_tariff_boundary_and_provenance():
    jan = tariff()
    feb = tariff(start="2025-02-01", end="2025-02-28", brokerage=0, reference="https://example.invalid/feb")
    rows = [feb, tariff(side="SELL"), tariff(product="DELIVERY"), tariff(venue="BSE"), jan]
    before = price_order(order(), rows)
    after = price_order(order(day=date(2025, 2, 1)), rows)
    assert before["tariff"] == jan.model_dump()
    assert after["tariff"] == feb.model_dump()
    assert before["fees_paise"]["brokerage"] == 3
    assert after["fees_paise"]["brokerage"] == 0
    assert after["pricing"] == "dated_tariff"
    assert after["statement_verified"] is False


@pytest.mark.parametrize("strict", [True, False])
def test_overlaps_and_gaps_never_silently_select_a_tariff(strict):
    with pytest.raises(HTTPException) as exc:
        price_order(order(), [tariff(), tariff(start="2025-01-31")], strict=strict)
    assert exc.value.status_code == 409 and "Overlapping" in exc.value.detail
    with pytest.raises(HTTPException) as exc:
        price_order(order(), [tariff(end="2025-01-30")], strict=strict)
    assert exc.value.status_code == 409 and "Missing" in exc.value.detail


def test_estimate_requires_opt_in_and_never_claims_statement_verification():
    with pytest.raises(HTTPException):
        price_order(order(), [])
    with pytest.raises(HTTPException):
        price_order(order(product="DELIVERY"), [], strict=False)
    estimate = price_order(order(), [], strict=False)
    assert estimate["tariff"] is None
    assert estimate["pricing"] == "undated_portfolio_v1_estimate"
    assert estimate["statement_verified"] is False


@pytest.mark.parametrize("side,exit_side,entry,exit_price,net", [
    ("BUY", "SELL", 10_003, 10_998, 987),
    ("SELL", "BUY", 9_999, 11_002, -1_011),
])
def test_long_and_short_cash_flow_includes_adverse_slippage_once(side, exit_side, entry, exit_price, net):
    rows = [tariff(), tariff(side="SELL")]
    first = price_order(order(10_001, side=side, slippage_bp=1), rows)
    last = price_order(order(11_000, side=exit_side, slippage_bp=1, spread_embedded=False), rows)
    assert first["spread_embedded"] is True and last["spread_embedded"] is False
    assert first["turnover_paise"] == entry and last["turnover_paise"] == exit_price
    assert first["slippage_paise"] == last["slippage_paise"] == 2
    # Each leg incurs three paise brokerage and one paisa GST.
    assert first["cash_flow_paise"] + last["cash_flow_paise"] == net


@pytest.mark.parametrize("price,stamp,stt", [(4_999, 0, 0), (5_000, 1, 100)])
def test_side_specific_half_paisa_and_half_rupee(price, stamp, stt):
    rows = [tariff(stamp=1000), tariff(side="SELL", stt=100_000)]
    buy = price_order(order(price), rows)["fees_paise"]
    sell = price_order(order(price, side="SELL"), rows)["fees_paise"]
    assert (buy["stamp"], buy["stt"]) == (stamp, 0)
    assert (sell["stamp"], sell["stt"]) == (0, stt)


def test_partial_fills_share_one_cap_and_reconcile_every_component():
    part = Fill(quantity=500, reference_paise=10_000)
    split = price_order(order(fills=[part, part]), [tariff()])
    whole = price_order(order(fills=[Fill(quantity=1000, reference_paise=10_000)]), [tariff()])
    expected = dict(brokerage=2000, exchange=307, sebi=10, gst=417, stamp=300, stt=0)
    assert [f["fees_paise"]["brokerage"] for f in split["fills"]] == [1500, 500]
    assert split["fees_paise"] == whole["fees_paise"] == expected
    for key, total in expected.items():
        assert sum(f["fees_paise"][key] for f in split["fills"]) == total
    assert sum(f["cash_flow_paise"] for f in split["fills"]) == whole["cash_flow_paise"] == -10_003_034


def test_invalid_paise_or_execution_price_rejected():
    with pytest.raises(ValueError):
        order(10.5)
    with pytest.raises(HTTPException):
        price_order(order(1, side="SELL", slippage_bp=1), [tariff(side="SELL")])
