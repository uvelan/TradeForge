"""Closed-candle sequence checks. Synthetic prices never enter the MT5 comparison."""
from datetime import date

import numpy as np
import pytest

from research_backend.app.midnight_live import LiveSession
from research_backend.app.midnight_market import stamp
from research_backend.app.strategy_midnight import SEQUENTIAL_RULES, source_inputs
from scripts.midnight_backtest import evaluate
from scripts.midnight_strategy_fixture import m3

DAY = date(2026, 6, 8)
START = stamp(DAY)


def setup_bars(i):
    if i == 4:
        return 133220, 133225, 132780, 133222
    if i < 40:
        return m3(i)
    if i == 40:
        return 133070, 133080, 133060, 133070
    if i == 41:
        return 133070, 133090, 133058, 133068
    if i < 45:
        return 133065, 133070, 133050, 133057
    if i < 50:
        return 133045, 133048, 133025, 133030
    if i < 55:
        return 133015, 133025, 132995 if i == 52 else 133005, 133010
    if i < 60:
        return 133010, 133030 if i == 56 else 133018, 133002, 133012
    if i == 60:
        return 133012, 133013, 132764, 132780
    if i == 61:
        return 132780, 132980, 132760, 132775
    return 132775, 132998, 132770, 132810


def sample(side="short", breach=False):
    ticks = []
    for i in range(65):
        o, h, l, c = setup_bars(i)
        if breach and i == 55:
            h = 133091
        for sec in range(0, 180, 2 if i == 60 else 4):
            bid = (o, h, l, c)[sec // 45]
            if side == "long":
                bid = 266000 - bid
            ticks.append([(START + 180*i + sec)*1000, bid, bid+2])
    return LiveSession(DAY, np.array(ticks), None)


def run(market, cutoff, calendar):
    return evaluate(market, "GBPUSD", DAY, "test", SEQUENTIAL_RULES, "sequential", cutoff, calendar)[1]


@pytest.mark.parametrize("side", ["long", "short"])
def test_distinct_closes_and_cutoff_parity(side):
    market = sample(side)
    _, _, cal = source_inputs("archived", variant="sequential")
    sweep, reaction, confirmation, decision = [START + n*180 for n in (42, 60, 61, 62)]
    def case(at):
        return next(c for c in run(market, at, cal) if c["arm"] == sweep and c["branch"] == side)
    assert not any(c["arm"] == sweep for c in run(market, sweep-1, cal))
    assert case(sweep)["events"] == [{"state":"swept", "at":sweep}]
    assert case(reaction-1)["reaction"] is None
    assert case(reaction)["reaction"]["at"] == reaction
    assert "mss" not in case(confirmation-1)
    assert case(confirmation)["mss"]["at"] == confirmation
    assert "plan" not in case(decision-1)
    result = case(decision)
    assert result["decision"] == decision
    assert result["events"][-1]["state"] == "qualified", result.get("plan")
    assert [e["state"] for e in result["events"]] == ["swept", "reaction", "armed", "mss", "qualified"]
    assert case(decision+180)["events"][:5] == result["events"]


def test_sweep_breach_and_unknown_calendar_block():
    _, _, cal = source_inputs("archived", variant="sequential")
    for market, calendar, reason in [(sample(breach=True), cal, "SWEEP_EXTREME_BREACHED"),
                                     (sample(), None, "UNKNOWN_CALENDAR")]:
        case = next(c for c in run(market, START+62*180, calendar) if c["arm"] == START+42*180 and c["branch"]=="short")
        assert case["first_blocker"] == reason
        assert "plan" not in case


def test_news_at_reaction_prevents_arming():
    when = START + 60*180
    calendar = {
        "coverage": [dict(currency=c, start=START, end=START+86400, published=START) for c in ("USD", "GBP")],
        "events": [dict(at=when, currency="USD", impact="high", published=when)],
    }
    case = next(c for c in run(sample(), when, calendar) if c["arm"] == START+42*180 and c["branch"]=="short")
    assert case["first_blocker"] == "NEWS_BLACKOUT"
    assert [e["state"] for e in case["events"]] == ["swept", "reaction", "rejected"]


def test_sequential_saved_and_market_replay(client, tmp_path, monkeypatch):
    import json
    from hashlib import sha256

    import pyarrow as pa
    import pyarrow.parquet as pq
    from research_backend.app import midnight_calendar

    ticks = sample().session(DAY)[0]
    quotes = tmp_path / "test.parquet"
    pq.write_table(pa.table({k:ticks[:, i] for i,k in enumerate(("ms","bid","ask"))}), quotes)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(dict(feed=SEQUENTIAL_RULES["feed"], partitions=[
        dict(symbol="GBPUSD", day=str(DAY), file=quotes.name, rows=len(ticks),
             sha256=sha256(quotes.read_bytes()).hexdigest())])))
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST", str(manifest))
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_QUOTES", str(tmp_path))
    monkeypatch.setattr(midnight_calendar, "QUOTE_MANIFEST", manifest)
    base = "/api/strategies/v1"
    templates = {row["id"]:row["definition"] for row in client.get(base+"/templates").json()}
    original = templates["midnight-fvg"]
    definition = templates["midnight-sequential-v2"]
    assert original["variant"] == "strict"
    pin = definition["input_pin"]
    assert pin["rules_sha256"] != original["input_pin"]["rules_sha256"]
    assert not client.post(base+"/validate", json=definition | {"input_pin":original["input_pin"]}).json()["valid"]
    saved = client.post(base, json=definition).json()
    route = f'{base}/{saved["strategy_id"]}/midnight-runs'
    result = client.post(route, json=dict(version=1,symbol="GBPUSD",day=str(DAY))).json()
    assert result["evaluator_version"] == 2 and result["variant"] == "sequential"
    case = next(c for c in result["cases"] if c["arm"] == START+42*180 and c["branch"]=="short")
    assert case["process_grade"] == "PASS" and case["steps"]["reaction"] == "PASS"
    replay = route + "/" + result["run_id"] + "/replay"
    market = f"/api/midnight/GBPUSD/{DAY}/sequential"
    for at in (case["reaction"]["at"]-1, case["reaction"]["at"], case["decision"]):
        bound = client.get(replay, params={"case":case["id"], "at":at}).json()
        public = client.get(market, params={"run":pin["id"], "at":at}).json()
        for frame in (bound, public):
            c = next(c for c in frame["cases"] if c["id"] == case["id"])
            assert bool(c["reaction"]) == (at >= case["reaction"]["at"])
            assert ("plan" in c) == (at == case["decision"])
    assert client.get(market, params={"run":original["input_pin"]["id"]}).status_code == 409


def context_session(side="short", *, breach=False, wait=0, wide=False, broken=False):
    from research_backend.app.midnight_market import Bar
    ticks = []
    for i in range(70):
        if 60 <= i < 60+wait:
            bar = (133010, 133060, 133005, 133055 if broken else 133012)
        elif i == 60+wait:
            bar = (133012, 133091, 133002, 133012)
        else:
            bar = setup_bars(i if i < 60 else i-wait-1)
        for sec in range(0,180,2 if i==61+wait else 4):
            bid = bar[sec//45]
            if breach and i==61+wait and sec==48:
                bid = 133092
            if side=="long":
                bid = 266000-bid
            ticks.append(((START+i*180+sec)*1000, bid, bid+(20 if wide and i==61 and not sec else 2)))
    evening = {t:Bar(t,133000,133030,132970,133000,5) for t in range(START-7*3600,START,60)}
    previous = Bar(START-3*86400-7*3600,133000,133600,132400,133000,9600)
    return LiveSession(DAY, np.array(ticks), previous, evening)


def context_run(market, at, calendar):
    from research_backend.app.strategy_midnight import CONTEXT_RULES
    return evaluate(market,"GBPUSD",DAY,"test",CONTEXT_RULES,"context",at,calendar)


@pytest.mark.parametrize("side", ["short", "long"])
def test_context_first_closed_candles_and_risk(side):
    market = context_session(side)
    _, _, calendar = source_inputs("archived",variant="context")
    context, sweep, mss, decision = [START+i*180 for i in (60,61,62,63)]
    def pick(at):
        return next(c for c in context_run(market,at,calendar)[1] if c["arm"]==sweep and c["branch"]==side)
    assert all(z["at"] < context for z in context_run(market,context-1,calendar)[0]["m15_contexts"])
    assert any(z["at"] == context for z in context_run(market,context,calendar)[0]["m15_contexts"])
    assert not any(c["arm"]==sweep for c in context_run(market,sweep-1,calendar)[1])
    assert pick(sweep)["reaction"]["at"] == context
    assert pick(sweep)["earliest_confirmation"] == mss
    assert "mss" not in pick(mss-1)
    assert pick(mss)["mss"]["at"] == mss
    assert "plan" not in pick(decision-1)
    case = pick(decision)
    assert [e["state"] for e in case["events"]] == ["context","swept","armed","mss","qualified"]
    assert case["plan"]["planned_R"] >= 1.5 and case["plan"]["size"]["risk_usd"] <= 50
    assert abs(case["plan"]["stop"] - case["sweep"]["extreme"]) == 5
    assert case["plan"]["target_source"].startswith("d1_previous")


def test_context_freshness_and_guardrails():
    _, _, cal = source_inputs("archived",variant="context")
    def cases(calendar=cal, **kwargs):
        return [r for r in context_run(context_session(**kwargs),START+68*180,calendar)[1]
                if r["branch"]=="short" and r["reaction"]["at"]==START+60*180]
    assert not cases(calendar=None)
    assert not cases(wait=5)
    assert not cases(wait=1,broken=True)
    assert cases(wait=4)[0]["arm"] == START+65*180
    assert cases(wide=True)[0]["first_blocker"] == "STALE_OR_WIDE_QUOTE"
    assert cases(breach=True)[0]["breach"]["points"] == 1
    assert "plan" not in cases(breach=True)[0]


def test_context_rules_independent_and_frozen(client):
    from research_backend.app.strategy_midnight import rules_for
    original = rules_for("external")["variants"]["external"]
    new = rules_for("context")["variants"]["context"]
    assert {k for k in original if original[k] != new[k]} == {"name","reaction","confirmation"}
    templates = {row["id"]:row["definition"] for row in client.get("/api/strategies/v1/templates").json()}
    context = templates["midnight-context-v4"]
    assert context["variant"] == "context"
    assert context["input_pin"]["id"] != templates["midnight-external-v3"]["input_pin"]["id"]
    assert client.post("/api/strategies/v1/validate",json=context).json()["valid"]
