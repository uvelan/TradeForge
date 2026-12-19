"""Synthetic annual statement heads and cash-flow-adjusted benchmark comparisons."""

from copy import deepcopy
from datetime import date, datetime, timedelta
from itertools import permutations

import pytest

from research_backend.app.invest_metrics import metrics, performance


SCOPE = "CONSOLIDATED"
PRIOR = dict(revenue=100_000, net_income=10_000, equity=70_000)
CURRENT = dict(revenue=120_000, net_income=12_000, operating_cash_flow=14_000, capex=4_000,
               debt=20_000, cash=25_000, equity=80_000, ebitda=24_000)


def filing(id_char, day, values, **fields):
    published = fields.pop("published", day+"T18:00:00+05:30")
    received = int(datetime.fromisoformat(published).timestamp()*1000)
    row = dict(id=id_char*64, kind="FILING", scope=SCOPE, frequency="ANNUAL", currency="INR", unit="PAISE",
               period=day, published=published, received_ms=received, values=values)
    return dict(row, **fields)


def screen(rows, cap=240_000, day="2026-05-31"):
    return metrics(rows, day=day, scope=SCOPE, market_cap=cap)


def test_same_scope_annual_pair_and_exact_multiples_are_order_independent():
    rows = [filing("a", "2024-03-31", PRIOR), filing("b", "2025-03-31", CURRENT),
            filing("c", "2026-03-31", PRIOR, scope="STANDALONE"),
            filing("d", "2025-12-31", PRIOR, frequency="QUARTERLY")]
    original = deepcopy(rows)
    expected = dict(CURRENT, period="2025-03-31", prior_period="2024-03-31", scope=SCOPE,
                    filing_id="b"*64, prior_filing_id="a"*64, market_cap=240_000,
                    revenue_growth_bps=2000, earnings_growth_bps=2000, net_margin_bps=1000,
                    ebitda_margin_bps=2000, debt_to_equity_bps=2500, roe_bps=1600,
                    free_cash_flow=10_000, net_debt=-5000, pe_x100=2000, pb_x100=300,
                    fcf_yield_bps=417, unknown=[], issues=[])
    for shuffled in permutations(rows):
        assert screen(list(shuffled)) == expected
    assert rows == original


def test_publication_and_receipt_each_obey_indian_midnight():
    eligible = filing("a", "2025-03-31", PRIOR, published="2025-04-30T18:29:59.999+00:00")
    boundary = eligible["received_ms"]+1
    for row in [dict(eligible, received_ms=boundary),
                dict(eligible, published="2025-04-30T18:30:00+00:00")]:
        result = screen([row], day="2025-04-30")
        assert result["filing_id"] is result["period"] is None
        assert result["issues"] == ["NO_ANNUAL_FILING"]
        assert "revenue" in result["unknown"]
    assert screen([eligible], day="2025-04-30")["filing_id"] == "a"*64
    assert screen([dict(eligible, received_ms=boundary)], day="2025-05-01")["filing_id"] == "a"*64


@pytest.mark.parametrize("prior,current,comparable", [
    ("2024-02-29", "2025-02-28", True), ("2023-02-28", "2024-02-29", True),
    ("2024-03-30", "2025-03-31", False), ("2023-03-31", "2025-03-31", False),
    ("2024-12-31", "2025-03-31", False),
])
def test_only_adjacent_reporting_years_support_comparisons(prior, current, comparable):
    result = screen([filing("a", prior, PRIOR), filing("b", current, CURRENT)])
    assert result["prior_period"] == (prior if comparable else None)
    assert result["revenue_growth_bps"] == (2000 if comparable else None)
    assert result["roe_bps"] == (1600 if comparable else None)
    assert result["issues"] == ([] if comparable else ["NO_COMPARABLE_YEAR"])


def test_cannot_skip_intervening_fiscal_change_or_patch_missing_values_from_old_reports():
    old = filing("a", "2024-03-31", CURRENT)
    change = filing("b", "2024-12-31", PRIOR)
    today = filing("c", "2025-03-31", dict(revenue=100, net_income=None, operating_cash_flow=-2))
    result = screen([old, change, today], cap=None)
    assert result["prior_filing_id"] is None and result["revenue"] == 100
    for key in ("earnings_growth_bps", "net_income", "capex", "free_cash_flow", "market_cap",
                "net_margin_bps", "ebitda_margin_bps", "roe_bps", "net_debt", "fcf_yield_bps", "pb_x100"):
        assert result[key] is None and key in result["unknown"]


def test_nonpositive_bases_and_ambiguous_cash_signs_are_never_absolute_values():
    old = dict(PRIOR, revenue=0, net_income=-100, equity=-200)
    now = dict(CURRENT, net_income=-3000, capex=-100, cash=-26, debt=-40)
    result = screen([filing("a", "2024-03-31", old), filing("b", "2025-03-31", now)])
    assert result["net_margin_bps"] == -250
    assert result["pe_x100"] is result["roe_bps"] is result["debt_to_equity_bps"] is None
    assert result["revenue_growth_bps"] is result["earnings_growth_bps"] is None
    assert result["free_cash_flow"] is result["net_debt"] is None
    assert {"NEGATIVE_CAPEX", "NEGATIVE_CASH", "NEGATIVE_DEBT", "NONPOSITIVE_PRIOR_EARNINGS"} <= set(result["issues"])


def test_zero_capex_is_explicit_and_half_ties_round_away_without_rounding_mean_equity():
    now = dict(CURRENT, revenue=20000, net_income=-1, ebitda=1, capex=0, operating_cash_flow=-1, equity=4)
    old = dict(PRIOR, equity=3)
    result = screen([filing("a", "2024-03-31", old), filing("b", "2025-03-31", now)], cap=20000)
    assert result["net_margin_bps"] == -1 and result["ebitda_margin_bps"] == 1
    assert result["free_cash_flow"] == result["fcf_yield_bps"] == -1
    assert result["roe_bps"] == -2857


def test_exact_growth_with_large_valid_amounts_does_not_export_an_unsafe_intermediate():
    large = 2**53-1
    rows = [filing("a", "2024-03-31", {"net_income": large}),
            filing("b", "2025-03-31", {"net_income": -large})]
    assert screen(rows)["earnings_growth_bps"] == -20000


@pytest.mark.parametrize("bad", [
    dict(currency="USD"), dict(unit="RUPEES"), dict(values={"cash": True}), dict(values={"debt": 11.5}),
    dict(period="2025-02-29"), dict(period="2025-04-01"), dict(id="bad"),
    dict(values={"net_income": 2**53}), dict(published="2025-03-31T00:00:00"),
    dict(received_ms=1), dict(values={"cash": 0, "debt": 2**53-1, "equity": 1}),
])
def test_bad_units_period_clock_precision_and_unsafe_output_fail_closed(bad):
    with pytest.raises(ValueError):
        screen([dict(filing("a", "2025-03-31", CURRENT), **bad)])


def test_duplicate_heads_and_nonpositive_market_cap_are_rejected():
    base = filing("a", "2025-03-31", CURRENT)
    with pytest.raises(ValueError):
        screen([base, dict(base, id="b"*64)])
    with pytest.raises(ValueError):
        screen([base], cap=0)


def point(day, nav, benchmark=10000, flow=0):
    return dict(day=f"2026-03-{day:02d}", nav=nav, benchmark=benchmark, flow=flow)


def test_end_flows_are_separate_from_wealth_and_reference_drawdown():
    # One 10% gain, a 20% loss, then a 25% recovery. Raw NAV rises on the loss day.
    points = [point(2, 10000), point(3, 11000, 10500), point(4, 13800, 8400, 5000),
              point(5, 13250, 10600, -4000)]
    assert performance(points) == dict(start_day="2026-03-02", end_day="2026-03-05", observations=4,
                                       opening_nav=10000, closing_nav=13250, deposits=5000, withdrawals=4000,
                                       net_flow=1000, gain=2250, return_bps=1000, benchmark_return_bps=600,
                                       excess_bps=400, max_drawdown_bps=2000, benchmark_drawdown_bps=2000)


def test_deposits_and_withdrawals_alone_have_no_return_or_drawdown():
    result = performance([point(2, 100), point(3, 200, flow=100), point(4, 20, flow=-180)])
    assert result["gain"] == result["return_bps"] == result["max_drawdown_bps"] == 0


def test_excess_is_rounded_after_subtraction_and_drawdown_uses_compounded_peaks():
    result = performance([point(2, 20000, 20000), point(3, 20001, 19999)])
    assert (result["return_bps"], result["benchmark_return_bps"], result["excess_bps"]) == (1, -1, 1)
    down = performance([point(2, 10000), point(3, 9000), point(4, 8100), point(5, 12000), point(6, 10000)])
    assert down["max_drawdown_bps"] == 1900 and down["return_bps"] == 0


def test_long_chain_retains_single_paise_precision():
    first = date(2020, 1, 1)
    points = [dict(day=(first+timedelta(days=i)).isoformat(), nav=20000+i, benchmark=20000, flow=0)
              for i in range(2048)]
    assert performance(points)["return_bps"] == 1024
    with pytest.raises(ValueError):
        performance(points+[points[-1]])


def test_many_small_daily_losses_accumulate_before_drawdown_rounding():
    # Each one-paise loss is below half a basis point. The full wealth path must
    # still reflect all of them, even when the daily flow restores the same NAV.
    first = date(2024, 1, 1)
    points = [dict(day=(first+timedelta(days=i)).isoformat(), nav=100000, benchmark=1, flow=int(i>0))
              for i in range(101)]
    result = performance(points)
    assert (result["return_bps"], result["max_drawdown_bps"], result["gain"]) == (-10, 10, -100)


@pytest.mark.parametrize("points", [
    [], [point(2, 10)], [point(2, 10), point(2, 12)], [point(5, 15), point(4, 10)],
    [point(2, 10, flow=1), point(3, 20)], [point(2, 10), point(3, 10, flow=10)],
    [point(2, 10), point(3, 0)], [point(2, 10), point(3, 20, 0)],
    [point(2, 10), point(3, 20, True)], [point(2, 1), point(3, 2**53-1)],
    [point(2, 10), point(3, 20.0)], [point(2, 10), point(32, 20)],
])
def test_invalid_performance_series_produce_no_partial_measurements(points):
    with pytest.raises(ValueError):
        performance(points)
