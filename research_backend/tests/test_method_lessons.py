"""Test the curated examples with synthetic inputs and the actual rule functions."""
from graphlib import TopologicalSorter
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from research_backend.app import event_store, fvg, indicators, paper_budget, paper_ledger, portfolio_risk, smt
from research_backend.app.indicator_engine import Evaluation, evaluate
from research_backend.app.markets import feature_readiness, forward, portfolio, stream_store, structure
from research_backend.app.method_lessons import LESSONS
from scripts.journal_examples import EXAMPLES

ROOT = Path(__file__).resolve().parents[2]
EVENTS = {"instrument.mapping.v1", "operations.ownership.v1", "capture.rotation.v1", "capture.readiness.v1",
          "events.delivery.v1", "paper.reservations.v1", "invest.revisions.v1"}


def test_public_sources_index_ids_and_acyclic_prerequisites():
    with (ROOT / "research_backend/app/method_index.jsonl").open(encoding="utf-8") as stream:
        next(stream)
        inventory = {json.loads(row)["id"] for row in stream}
    assert EVENTS <= LESSONS.keys() and LESSONS.keys() - EVENTS <= inventory
    assert set(TopologicalSorter({k: v["prerequisites"] for k, v in LESSONS.items()}).static_order()) == LESSONS.keys()
    for item in LESSONS.values():
        assert item["market"] in {"FX", "India", "FX and India"}
        for field in ("title", "summary", "rule", "example", "near_miss", "limits", "live", "timeframe",
                      "horizon", "difficulty"):
            assert isinstance(item[field], str) and item[field].strip()
        assert item["aliases"] and len(set(item["aliases"])) == len(item["aliases"])
        source = ROOT / item["source"]
        assert source.is_file() and source.resolve().is_relative_to(ROOT)
        assert source.suffix == ".py" and item["source"].split("/")[0] in {"research_backend", "scripts", "tradeforge"}
    assert {"AFTER_COST_RR", "CAPITAL_LIMIT"} <= set(LESSONS["paper.reservations.v1"]["aliases"])
    assert {"PEER_MISSING", "WAIT_OVERLAP", "PEER_STALE"} <= set(LESSONS["capture.readiness.v1"]["aliases"])


def test_gap_geometry_and_exact_cost_threshold():
    case = EXAMPLES["A"]
    first, _, third = case["ohlc_points"]
    assert fvg.gap_bounds(first[1], first[2], third[1], third[2]) == ("BULLISH", 110000, 110060)
    assert fvg.gap_bounds(first[1], first[2], third[1], first[1]) is None
    assert "six pips" in LESSONS["indicator.fair_value_gap"]["example"]
    item = dict(tick_size=1, scale=100000, quantity_step=1000, venue="FX", currency="USD", order_types=["MARKET"])
    account = dict(currency="USD", min_rr_bps=case["minimum_multiple"]*10000)
    quote = SimpleNamespace(ask=case["entry_ask"], bid=110030)
    # At this scale 1000 units give one cent per point. Five cents each side add one pip.
    req = SimpleNamespace(stop=case["stop_bid"], quantity=1000, side="BUY", slippage=0,
                          fee_per_side=case["extra_cost_points"]//2)
    req.target = case["targets_bid"][0]
    with pytest.raises(paper_budget.Blocked, match="AFTER_COST_RR"):
        paper_budget.plan(account, item, req, quote, None, 0)
    rejected = paper_budget.plan(dict(account, min_rr_bps=1), item, req, quote, None, 0)
    req.target = case["targets_bid"][1]
    accepted = paper_budget.plan(account, item, req, quote, None, 0)
    for terms, section in [(rejected, "example"), (accepted, "near_miss")]:
        assert terms["risk"] == 110
        assert f'{terms["reward"]/terms["risk"]:.2f}' in LESSONS["trade.rr"][section]


def test_both_pending_positions_consume_the_same_capital():
    account = paper_budget.Account(portfolio="demo", currency="INR", capital=100000, risk_limit=10000)
    state = paper_ledger._initial(account.model_dump(), 0)
    for identifier, price in [("a", 60000), ("b", 45000)]:
        item = dict(identity=identifier, isin=identifier, venue="NSE", scale=100, currency="INR")
        state["pending"][identifier] = dict(item=item, side=1, slippage=0, remaining=1, entry=price,
                                            fee_remaining=0, fee_per_side=0, stop=price-100,
                                            quote=dict(bid=price, ask=price))
        if identifier == "a":
            paper_budget.revalue(state, None, 0, increasing=True)
            assert state["cash"] - state["capital_held"] == 40000
    with pytest.raises(paper_budget.Blocked, match="CAPITAL_LIMIT"):
        paper_budget.revalue(state, None, 0, increasing=True)


def test_split_partial_exits_and_abstention_are_distinct_exercises():
    case = EXAMPLES["B"]
    pos = dict(quantity=10, lots=[[case["entry_paise"], 10]], item=dict(scale=100), side=1, opened_ms=0)
    gross = []
    for (n, price), remaining in zip(case["exits"], [5, 0], strict=True):
        fill = SimpleNamespace(quantity=n, price=price, reservation="demo", quote=SimpleNamespace(observed_ms=price))
        _, amount = paper_ledger._reduce(dict(pending={}), fill, pos)
        assert pos["quantity"] == remaining
        gross.append(amount)
    assert gross == [500, 1100]
    net = sum(gross) - 10 * case["cost_paise_per_share"]
    assert f"₹{net/100:.2f}" in LESSONS["trade.partial"]["example"]
    split = EXAMPLES["C"]
    for factor in [1, split["split_factor"]]:
        price, eps = split["price_paise"] // factor, split["earnings_paise"] // factor
        assert price * split["shares"] * factor == 400000
        assert price == eps * split["expected_multiple"]
        assert f"₹{price//100} ÷ ₹{eps//100}" in LESSONS["invest.pe"]["example"]
    assert EXAMPLES["D"]["expected_action"] in LESSONS["agent.abstain"]["aliases"]


def test_averages_and_true_range_include_warmup_and_gap():
    assert indicators.average([100, 101, 102, 106], 3, "SMA") == [None, None, 101, 103]
    assert indicators.average([100, 101, 102, 106], 3, "EMA") == [None, None, 101, 103.5]
    bars = [indicators.Bar(time=0, open=101, high=102, low=99, close=100),
            indicators.Bar(time=60, open=104, high=105, low=103, close=104)]
    assert indicators.atr(bars, 2)["ATR"] == [None, 4]


@pytest.mark.parametrize("high,close,status", [(1.102, 1.101, "LOW_SWEPT_RECLAIMED"),
                                             (1.102, 1.100, "LOW_SWEEP_CANDIDATE"),
                                             (1.106, 1.101, "AMBIGUOUS")])
def test_crt_needs_a_complete_hour_and_same_bar_reclaim(high, close, status):
    start = 1_800_000_000
    bars = [dict(time=start+i*300, available_at=start+(i+1)*300, open=1.101, high=1.105, low=1.100,
                 close=1.102) for i in range(13)]
    bars[-1].update(low=1.099, high=high, close=close)
    request = Evaluation(source="DEMO", symbol="EURUSD", timeframe="M5", cutoff=start+13*300,
                         price_basis="SIMULATED", feed_id="lesson-v1", candles=bars,
                         indicators=[dict(id="candle_range_theory", crt=dict(reference_frame="H1"))])
    result = evaluate(request)["results"][0]
    assert result["crt_formations"][0]["constituents"] == 12
    assert result["crt_sweeps"][0]["state"] == status


def test_smt_pivots_and_confirmation_become_available_at_different_times():
    def highs(values):
        return [indicators.Bar(time=i*60, open=v-1, high=v, low=v-2, close=v-1) for i, v in enumerate(values)]
    primary = highs([11, 12, 15, 12, 11, 12, 17, 12, 11, 12, 13])
    peer = highs([23, 25, 30, 25, 23, 25, 28, 25, 23, 25, 32])
    for size, status in enumerate([None, "SMT_CANDIDATE", "SMT_CONFIRMED", "SMT_INVALIDATED"], 8):
        found = smt.detect_smt(primary[:size], peer[:size], 2, 60, alignment_bars=0)
        assert [item["status"] for item in found] == ([status] if status else [])


def _cash(signal="VWAP", window=5, **options):
    return portfolio.Rules(signal=signal, side="BUY", window=window, volume_pct=100, capital=100000,
                           risk=50, daily_loss=150, stop=50, reward=2, slots=3, slip=5, **options)


def _bars(prices):
    return [[i*60000, p, p, p, p, 100] for i, p in enumerate(prices)]


def test_indian_cash_rules_run_on_their_actual_windows():
    b = EXAMPLES["B"]
    rows = b["bars"]
    assert portfolio.signal(_cash(), rows) == 1
    assert portfolio.signal(_cash(), [*rows[:-2], b["no_cross_previous"], rows[-1]]) == 0
    reference = sum(sum(r[2:5]) * r[5] for r in rows[:-1]) // 3
    assert reference == 6075000 and sum(r[5] for r in rows[:-1]) == 600
    assert f"₹{reference//100:,}" in LESSONS["cash.signal.vwap"]["example"]
    for close, expected in [(10405, 1), (10400, 0)]:
        assert portfolio.signal(_cash("RANGE"), [*rows[:-1], [300000, 10100, 10410, 10100, close, 150]],
                                opening=0) == expected
    rising = _bars([10000] + [10600]*5 + [10700])
    assert portfolio.signal(_cash("TREND", 6), rising) == 1
    assert portfolio.signal(_cash("TREND", 5), rising) == 0


def test_indian_smt_missing_and_failed_comparisons_have_different_reasons():
    rows = _bars([10000]*5 + [10100])
    rows[-2][2] = 10300
    rows[-1][2:4] = [10200, 9900]
    rule = structure.Structure(pattern="SMT", minutes=1, lookback=2, comparison="XYZ")
    for low, reason in [(None, "GATE_DATA_MISSING"), (20000, "SIGNAL"), (19900, "STRUCTURE")]:
        peer = _bars([20000]*5 + [low]) if low else []
        trace = {}
        portfolio.signal(_cash(structure=[rule]), rows, symbol="ABC", peers={"XYZ": peer}, trace=trace)
        assert trace["reason"] == reason
    crt = structure.Structure(pattern="CRT", minutes=1, lookback=2)
    assert structure.matches(crt, 1, rows, len(rows))
    rows[-1][2] = 10400
    assert not structure.matches(crt, 1, rows, len(rows))
    gap = structure.Structure(pattern="FVG", minutes=1, lookback=2)
    assert structure.matches(gap, 1, _bars([10000, 10200, 10100]), 3)
    assert not structure.matches(gap, 1, _bars([10000, 10200, 10000]), 3)


def test_spread_limit_and_no_book_examples_are_different_guards():
    state = dict(positions={}, cash=100000, day_open=100000, peak=100000, limits=dict(spread_points=12, slippage_points=2))
    order = dict(symbol="EURUSD", kind="MARKET", side="BUY", price=None, stop_points=14, target_points=50)
    for ask, message in [(110053, "Spread cap exceeded"), (110052, "Stop inside effective spread")]:
        state["quotes"] = dict(EURUSD=dict(bid=110040, ask=ask))
        with pytest.raises(ValueError, match=message):
            portfolio_risk.size(state, order, {})
    for ask, reason in [(None, "NO_BOOK"), (10140, "NO_BOOK"), (10155, "ELIGIBLE")]:
        quote = dict(bid=10145, last=10150, ask=ask, quality="OBSERVED", observed=1, received=2)
        session = dict(state="RUNNING", started=0, heartbeat=1, deadline=10000)
        assert forward.eligibility(dict(end=10000), {}, quote, 2, session) == reason


def test_inbox_delivery_is_independent_of_optional_channels():
    prefs = event_store.Preferences(revision=0, desktop=True, severities=["WARNING"]).model_dump()
    event = dict(key="a"*64, stage="SEGMENT_ROTATED", severity="INFO", symbol=None)
    assert [event_store._delivery(None, event, channel, prefs, 0)["state"]
            for channel in ["INBOX", "DESKTOP", "MOBILE"]] == ["DELIVERED", "FILTERED", "DISABLED"]


def test_rotation_preserves_sequence_and_closure_needs_the_overlap():
    source = "f"*64
    state = stream_store._new("d"*64, 2, stream_store.SEGMENT_MS)
    start = 10 * 3600 * 1000
    for n, segment in enumerate((1, 1, 2), 1):
        row = dict(identity="a"*64, kind="QUOTE", observed_ms=start+n, received_ms=start+n, ordinal=0)
        stream_store._advance(state, row, None)
        assert (row["seq"], state["segments"]) == (n, segment)

    def candle(at, prices):
        fields = ("open", "high", "low", "close")
        return dict(start_ms=at, end_ms=at+60000, count=4, gap=False, closed=True, source_id=source,
                    bid=dict(zip(fields, prices)), ask=dict(zip(fields, (v+1 for v in prices))))

    bars = [candle(start, [100, 103, 99, 102]), candle(start+60000, [102, 105, 101, 104])]
    end = start+120000
    point = dict(identity="a"*64, source_id=source, expected_source_id=source, venue="FX", symbol="EURUSD",
                 status="OPEN", active=True, session_start_ms=start, seq=9, quote_seq=9, gaps=[], bars=bars,
                 bid=104, ask=105, observed_ms=end+1000, received_ms=end+1000, published_ms=end+3000, cursor=end+3000)
    peer = dict(point, identity="b"*64, symbol="GBPUSD")
    result = feature_readiness.evaluate(point, [peer], at_ms=end+3000, frame="M1", lookback=2)
    assert result["ready"]
    combined = feature_readiness.evaluate(point, [], at_ms=end+3000, frame="M2", lookback=1)
    assert combined["bars"][0]["bid"] == dict(open=100, high=105, low=99, close=104)
    point["cursor"] = end+1000
    blocked = feature_readiness.evaluate(point, [None], at_ms=end+3000, frame="M1", lookback=2)
    assert {"PEER_MISSING", "WAIT_OVERLAP"} <= set(blocked["reasons"])
