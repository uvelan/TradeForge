"""Match the lesson input contracts and run their synthetic worked examples offline."""
from datetime import date
import json
from pathlib import Path

import numpy as np
from pydantic import ValidationError
import pytest

from research_backend.app import (
    crt_confluence, crt_entries, crt_ny, crt_peers, portfolio_risk as risk, recording_watch as watch,
    strategy_catalog, strategy_definitions as definitions, strategy_lessons as guides,
    three_candle_backtest as backtest, three_candle_crt as crt,
)
from research_backend.app.markets import daily_engine as daily, portfolio as cash, structure
from research_backend.app.midnight_market import Bar
from research_backend.app.offline_market_entry import limit_touched, stop_touched


SCHEMAS = {
    "cash": cash.Rules, "cash.filter": cash.Condition, "cash.structure": structure.Structure,
    "daily": daily.Rules, "order": risk.Order, "risk": risk.Limits, "command": risk.Command,
    "policy": definitions.RiskPolicy, "management": definitions.ManagementPolicy,
    "watch": watch.Rule, "crt.study": backtest.Study, "crt.ny.study": backtest.NewYorkStudy,
}


def inventory():
    with Path(guides.__file__).with_name("method_index.jsonl").open(encoding="utf-8") as stream:
        next(stream)
        return {row["id"]: row for row in map(json.loads, stream)
                if row["id"].split(".")[0] in guides._CONTEXTS}


ROWS = inventory()


def demo(key):
    return guides.lesson(ROWS[key])["demo"]


def test_all_current_guides_and_curated_data_preserved():
    assert len(ROWS) == 306
    assert demo("cash.screen_id")["correct"] == "Exclude the stock"
    questions = set()
    for key, row in ROWS.items():
        guide = guides.lesson(row)
        if key in guides.LESSONS:
            assert {k: v for k, v in guide.items() if k != "demo"} == guides.LESSONS[key]
        assert guide["market"] == row["market"] and guide["source"] == row["source"]
        assert all(guide[field] for field in ("summary", "rule", "live", "limits", "aliases", "prerequisites"))
        exercise = guide["demo"]
        assert exercise["correct"] != exercise["incorrect"] and exercise["explain"]
        assert exercise["pass_text"] == guide["example"] and exercise["fail_text"] == guide["near_miss"]
        assert exercise["unit"] and len(exercise["steps"]) == 3 and all(exercise["steps"])
        assert all(i["label"] and i["value"] for i in exercise["inputs"])
        questions.add(exercise["check"])
        exercise["steps"].clear()
        guide["aliases"].clear()
        fresh = guides.lesson(row)
        assert fresh["aliases"] and len(fresh["demo"]["steps"]) == 3
    assert len(questions) == len(ROWS)
    for key in ("builder.v3.indicators.fvg", "builder.v1.observations.smt_leader",
                "cash.side.unknown", "order.symbol.audusd", "watch.frame.d1", "crt.entry.unknown"):
        assert guides.lesson({"id": key}) is None


@pytest.mark.parametrize("prefix", SCHEMAS)
def test_all_field_options_and_exact_schema_limits(prefix):
    model = SCHEMAS[prefix]
    schema = model.model_json_schema()
    properties = schema.get("properties") or schema["$defs"][model.__name__]["properties"]
    for field, spec in properties.items():
        key = f"{prefix}.{field}"
        assert ROWS[key]["settings"] == spec
        for option in spec.get("enum", []):
            selected = f"{key}.{str(option).lower()}"
            assert ROWS[selected]["settings"] == {"selected": option, "field": spec}
            assert f"selected {option}" in demo(selected)["inputs"][-1]["value"]
        for bound in ("minimum", "maximum", "maxItems", "maxLength"):
            if bound in spec:
                assert str(spec[bound]) in demo(key)["inputs"][-1]["value"]


@pytest.mark.parametrize("version", [1, 2])
def test_builder_contracts_include_rejected_requests(version):
    catalog = strategy_catalog.capability_catalog(version)
    for section in ("indicators", "observations", "unsupported"):
        for name, item in catalog[section].items():
            key = f"builder.v{version}.{section}.{name.lower()}"
            assert ROWS[key]["settings"] == json.loads(json.dumps(item))
            exercise = demo(key)
            settings = exercise["inputs"][-1]["value"]
            if section == "unsupported":
                guide = guides.lesson(ROWS[key])
                prompt = json.dumps([guide["title"], exercise["check"], exercise["inputs"]], ensure_ascii=False)
                assert "unsupported" not in prompt.lower() and item not in prompt
                assert exercise["correct"] not in prompt and exercise["incorrect"] not in prompt
                assert exercise["correct"] in guide["example"]
                assert exercise["incorrect"] in guide["near_miss"]
                assert guide["rule"] in exercise["explain"]
                if name == "CRT_NATIVE_OR_OTHER_HTF":
                    assert "Schema 1" not in guide["rule"]
                    assert "H1" in exercise["correct"] and "M5" in exercise["correct"]
                else:
                    assert guide["rule"] == item
            if section == "observations":
                assert all(v in settings for v in item["values"] + item["operators"] + item["state_requirements"])
            if section == "indicators":
                assert all(f"{k.replace('_', ' ')} {v}" in settings for k, v in item["defaults"].items() if v is not None)


def test_fx_cent_rounding_spread_execution_and_budget():
    limits = risk.Limits(capital_cents=100000, trade_bps=50, portfolio_bps=200, daily_bps=100,
                         drawdown_bps=500, leverage=10, spread_points=12, slippage_points=3, fee_cents_per_lot=251)
    spec = limits.model_dump()
    assert demo("risk.fee_cents_per_lot")["correct"] == f"{risk.fee(spec, 1000)} cents"
    assert demo("risk.leverage")["correct"] == f"${risk.margin(spec, 1000, 110000) // 100} margin"
    quote = {"bid": 110000, "ask": 110010}
    order = risk.Order(symbol="EURUSD", kind="MARKET", side="BUY", stop_points=100, target_points=200,
                       expiry_seconds=90)
    o = order.model_dump()
    assert demo("risk.slippage_points")["correct"] == f"{risk.execution_price(o, quote, spec)/100000:.5f}"
    assert risk.execution_price(dict(o, kind="LIMIT", price=110011), quote, spec) == 110011
    assert not limit_touched(True, 109998, 110001, 110000)
    assert stop_touched(True, 110010, 110023, 110020)
    book = dict(limits=spec, positions={}, quotes={"EURUSD": quote}, cash=100000, peak=100000, day_open=100000)
    quote["ask"] = 110012
    result = risk.size(book, o, {})
    assert demo("risk.trade_bps")["correct"] == f"${result['budget']//100} maximum"
    assert result["risk"] <= result["budget"] == 500
    quote["ask"] += 1
    with pytest.raises(ValueError, match="Spread cap exceeded"):
        risk.size(book, o, {})
    for invalid in (dict(price=110000), dict(partial_points=50), dict(partial_points=200, partial_bps=5000)):
        with pytest.raises(ValidationError):
            risk.Order(**(o | invalid))


def test_command_payloads_and_strategy_units():
    params = dict(command_id="trial_run_01", revision=5)
    risk.Command(**params, action="ADVANCE", seconds=60)
    risk.Command(**params, action="EXIT", order_id="paper", quantity=2000)
    for changes in (dict(action="PAUSE", seconds=15), dict(action="ADVANCE", seconds=61),
                    dict(action="ORDER"), dict(action="EXIT", order_id="paper", quantity=1500),
                    dict(action="EXIT"), dict(action="TIGHTEN", order_id="paper", protection={"stop": 109900})):
        with pytest.raises(ValidationError):
            risk.Command(**params, **changes)
    assert definitions.RiskPolicy(account_risk_pct=1).account_risk_pct == 1
    with pytest.raises(ValidationError):
        definitions.RiskPolicy(account_risk_pct=2.1)
    management = definitions.ManagementPolicy(initial_stop={"kind":"FIXED_PIPS", "distance":12},
        target={"kind":"REWARD_MULTIPLE", "multiple":2.5}, time_exit={"unit":"ELIGIBLE_BARS", "count":3, "timeframe":"M5"})
    assert demo("management.target")["correct"] == f"{management.initial_stop.distance * management.target.multiple:g} pips"
    with pytest.raises(ValidationError):
        definitions.ManagementPolicy(partial_exit={"percent": 100, "at_r": 1})


def test_daily_next_open_and_three_night_charge():
    rules = daily.Rules(fast=2, slow=3, capital=10000, fee_bps=0, financing_bps=365)
    assert daily.positions([dict(close=c) for c in [98, 100, 102]], rules) == [False, False, False, True]
    assert not daily.positions([dict(close=100)]*3, rules)[-1]
    breakout = daily.Rules(fast=2, slow=3, method="BREAKOUT")
    prior = [dict(high=105, low=95, close=100)]*3
    for close in (105, 106):
        assert daily.positions(prior+[dict(high=106, low=95, close=close)], breakout)[-1] == (close == 106)
    bars = [dict(date=d, open=100, close=100) for d in ("2026-06-05","2026-06-08")]
    result = daily.simulate(bars, [True, True], rules, 0, 2)
    assert result["trades"][0]["financing"] == 3 and result["trades"][0]["pnl"] == -3
    assert demo("daily.financing_bps")["correct"] == "3 in carry"
    rules = daily.Rules(capital=1000, fee_bps=0)
    bars[-1]["close"] = 103
    trade, = daily.simulate(bars, [True, True], rules, 0, 2)["trades"]
    assert trade["units"] == 10 and trade["pnl"] == 30
    assert demo("daily.account.quote")["correct"] == "₹30 gain"


def cash_rules(**fields):
    base = dict(capital=10000, risk=50, daily_loss=200, stop=100, reward=2, slots=1, slip=0, window=5, volume_pct=100)
    return cash.Rules(**(base | fields))


def minutes(values):
    return [(i*60000, *row) for i,row in enumerate(values)]


def test_cash_rounded_stop_and_paired_reclaim():
    rules = cash_rules()
    book = cash.new(rules)
    assert book["cash"] == 1000000 and cash.daily_floor(book, rules) == 20000
    cash.enter(book, rules, "NSE", "DEMO", 1, 10001, 0)
    pos = book["positions"]["DEMO"]
    assert demo("cash.stop")["correct"] == f"{pos['distance']} paise"
    assert pos["stop"] == 9900 and pos["target"] == 10203
    with pytest.raises(ValidationError):
        cash_rules(queue_ahead=25)
    refs = [(price, price, price, price, volume) for price, volume in
            zip([10000,10200,10100,10200,10100],[100,200,100,50,150])]
    assert sum(r[3]*r[4] for r in refs)/sum(r[4] for r in refs) == 10125
    last = (10100,10150,10100,10150,150)
    assert cash.signal(cash_rules(signal="VWAP", volume_pct=125), minutes(refs+[last])) == 1
    assert not cash.signal(cash_rules(signal="VWAP", volume_pct=125), minutes(refs+[last[:4]+(149,)]))
    refs[-1] = (10100,10140,10020,10140,150)  # Same typical price, prior close already above VWAP.
    assert not cash.signal(cash_rules(signal="VWAP"), minutes(refs+[last]))


@pytest.mark.parametrize("interval", [1, 3, 5, 10, 15, 30, 60])
def test_cash_structure_clock(interval):
    rows = minutes([(100,103,100,101,100)]*(interval*4))
    assert len(structure.aggregate(rows, len(rows), interval, 4)) == 4
    assert not structure.aggregate(rows[:-1], len(rows)-1, interval, 4)
    assert demo(f"cash.structure.minutes.{interval}")["correct"] == f"{len(rows)} minutes"


def test_session_structure_resets_its_reference_when_a_segment_reopens():
    rule = structure.Structure(pattern="SESSION", minutes=1, lookback=3)
    morning = minutes([(100,108,99,101,10)]*3)
    reopened = minutes([(102,104,101,103,10)]*3+[(103,106,102,105,10)])
    start = 10*60000
    tape = morning + [(at+start, *data) for at, *data in reopened]
    exercise = demo("cash.structure.pattern.session")
    assert "after a break" in " ".join(exercise["steps"])
    assert "104" in exercise["correct"] and "108" in exercise["incorrect"]
    assert structure.matches(rule, 1, tape, len(tape), opening=start)
    assert not structure.matches(rule, 1, tape, len(tape), opening=0)
    missing_first = tape[:3]+tape[4:]
    assert structure.matches(rule, 1, missing_first, len(missing_first), opening=start, missing=None) is None


def test_cash_structure_same_primary_different_peer():
    rows = minutes([(101,103,100,101,10)]*3+[(100,102,99,101,10)])
    peer = minutes([(201,202,200,201,10)]*3+[(201,202,200,200,10)])
    rules = structure.Structure(pattern="SMT", comparison="PAIR", minutes=1)
    assert structure.matches(rules, 1, rows, 4, {"PAIR":peer}, "DEMO")
    peer[-1] = (180000,201,202,199,200,10)
    assert not structure.matches(rules, 1, rows, 4, {"PAIR":peer}, "DEMO")
    assert structure.matches(structure.Structure(pattern="CRT", minutes=1), 1, rows, 4)
    assert not structure.matches(structure.Structure(pattern="FVG", minutes=1), 1, rows, 4)


@pytest.mark.parametrize("kind, bars, config", [
    ("BREAKOUT", [(100,101,99,100), (100,103,99,101), (101,104,101,104)], {"lookback":2}),
    ("ENGULF", [(103,103,101,101), (100,104,100,104)], {}),
    ("LEVEL_CROSS", [(100,100,100,100), (100,101,100,101)], {"level":100}),
    ("RECLAIM", [(101,105,100,102), (102,104,99,101)], {}),
    ("SMA_CROSS", [(100,100,100,100)]*10+[(100,110,100,110)], {}),
    ("INSIDE_BREAK", [(101,105,100,102), (102,104,101,103), (103,106,103,106)], {}),
    ("BREAK_RETEST", [(101,105,100,102), (102,106,101,106), (106,107,105,107)], {}),
    ("SWEEP_SHIFT", [(101,105,100,102), (102,104,99,101), (101,106,101,106)], {}),
    ("FVG", [(100,100,98,100), (100,103,100,102), (102,104,102,103)], {}),
])
def test_watch_predicates_and_direction(kind, bars, config):
    rule = watch.Rule(name="Test", kind=kind, **config)
    suffix = [dict(open_ms=i*60000, bid=dict(open=o, high=h, low=l, close=c))
              for i, (o,h,l,c) in enumerate(bars)]
    assert rule.width == len(suffix)
    assert watch.evaluate(rule, suffix)[0] == "UP"
    assert demo("watch.kind."+kind.lower())["correct"].startswith("Up")
    assert not watch.evaluate(rule.model_copy(update={"direction":"DOWN"}), suffix)
    if kind == "LEVEL_CROSS":
        suffix[-1]["bid"]["close"] = 100
        assert not watch.evaluate(rule, suffix)
    if kind == "FVG":
        suffix[-1]["bid"]["low"] = 100
        assert not watch.evaluate(rule, suffix)


def test_watch_window_and_symbol():
    for frame, count in watch.FRAMES.items():
        key = "watch.frame."+frame.lower()
        if key in ROWS:
            assert demo(key)["correct"] == f"{3*count} minutes"
    with pytest.raises(ValidationError):
        watch.Rule(name="Test", kind="SMA_CROSS", frame="H1")
    assert watch.Rule(name="Test", kind="SMA_CROSS", frame="M30").width == 11
    with pytest.raises(ValidationError):
        watch.Rule(name="Test", kind="BREAKOUT", level=10, lookback=2)


def test_crt_clocks_and_paired_symbols():
    params = dict(symbol="EURUSD", start=date(2026,6,1), end=date(2026,6,1))
    for key, peer in crt_peers.PEERS.items():
        for prefix in ("crt.ny.study", "crt.study"):
            assert demo(prefix + ".symbol." + key.lower())["correct"] == peer
    for frames, (span, step) in crt.FRAMES.items():
        assert demo("crt.study.frames." + frames.lower())["correct"] == f"{span//step} slots"
        child = "M" + str(crt_confluence.CHILD[frames]//60)
        backtest.Study(**params, frames=frames, phase2=True, phase3=True, child_frame=child)
        with pytest.raises(ValidationError):
            backtest.Study(**params, frames=frames, phase3=True)
    with pytest.raises(ValidationError):
        backtest.NewYorkStudy(**params, first_hour=6, smt_reference="session")
    backtest.NewYorkStudy(**params, first_hour=7, smt_reference="session")
    with pytest.raises(ValidationError):
        backtest.Study(**(params | dict(end=date(2031,6,1))), frames="H4/M15")


def test_crt_gap_edge_and_confirmation_levels():
    trio = [Bar(0,99,100,98,100,1), Bar(60,100,105,99,104,1), Bar(120,104,106,103,105,1)]
    zone, = crt_entries.formations(trio, 60, {})
    assert zone.entry == 103 and demo("crt.entry.fvg")["correct"] == "Long edge 103"
    assert zone.flipped(Bar(180,104,104,99,99,1), 60, None).kind == "IFVG"
    assert not zone.flipped(Bar(180,104,104,99,100,1), 60, None)
    prior = [Bar(0,103,106,102,105,1), Bar(60,105,106,102,103,1), Bar(120,103,104,100,101,1)]
    assert crt.confirmation(prior, Bar(180,101,106,101,106,1), 1, "CISD") == (105,60)
    assert not crt.confirmation(prior, Bar(180,101,106,101,105,1), 1, "CISD")


@pytest.mark.parametrize("quotes, outcome, points", [
    ([(1001,99,100),(1500,89,90)], "stop", -11),
    ([(1001,99,100),(1500,122,123)], "target", 20),
    ([(1001,99,100),(2000,104,105)], "time", 4),
    ([(1001,99,100),(1500,102,103)], "unresolved_fill", None),
    ([(1001,120,121)], "cancelled", None),
    ([(1000,99,100),(1001,100,101)], "expired", None),
    ([(1001,100,101),(1500,101,102)], "block_used", None),
])
def test_crt_quotes_distinguish_missing_execution_from_loss(quotes, outcome, points):
    order = dict(direction="long", confirmed=1, entry=100, stop=90, target=120)
    if outcome == "block_used":
        order["zone"] = dict(kind="OB")
    result = crt.execute(order, np.asarray(quotes), 2000, None)
    assert (result["status"],result.get("points")) == (outcome,points)
    if points is not None:
        assert str(points) in demo("crt.outcome."+outcome)["correct"].replace("−","-")
    if outcome == "target":
        backtest.deduct_cost([result], 2)
        assert result["points"] == 18 and result["r"] == 1.8
        assert demo("crt.study.extra_cost_points")["correct"] == "18 points or 1.8R"


def test_ny_intra_bar_trigger_and_hourly_divergence():
    case = dict(intermediate=0, break_level=100, raid={"c":99}, entry=100, stop=90, target=120,
                direction="long")
    five = [Bar(0,99,101,98,99,1)]
    result = crt_ny.compare_clocks(case, 1, five, np.asarray([(120000,101,102),(300000,99,100)]),
                                   None, 600, 900000)
    assert result["intrabar"]["armed_ms"] == 120000 and result["close"]["status"] == "no_break"
    primary = [Bar(i*3600,101,103,low,102,1) for i,low in enumerate([101,100,99])]
    comparison = [Bar(i*3600,201,203,low,202,1) for i,low in enumerate([201,200,201])]
    assert crt_ny.hourly_smt(primary,comparison,1)["event"]["leader"] == "primary"
    comparison[-1] = Bar(7200,201,203,200,202,1)
    assert not crt_ny.hourly_smt(primary,comparison,1)
