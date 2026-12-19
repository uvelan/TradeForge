"""Numerical checks for the public topic walkthroughs. No profile or service is opened."""
from datetime import UTC, datetime
import json
from pathlib import Path
from statistics import correlation
from types import SimpleNamespace

import pytest

from research_backend.app import (
    activation_rules, agent_score, candidate_rules, crt_confluence, crt_entries, crt_phase7,
    crt_ranges, crt_sessions, holdings_engine, invest_metrics, invest_rebalance, london_setup,
    midnight_detector, midnight_policy, paper_budget, paper_goals, shadow_review,
    three_candle_crt as crt, topic_lessons, walk_forward,
)
from research_backend.app.markets import eligibility
from research_backend.app.method_lessons import LESSONS
from research_backend.app.midnight_market import Bar


def inventory():
    with Path(topic_lessons.__file__).with_name("method_index.jsonl").open(encoding="utf-8") as stream:
        sources = json.loads(next(stream))["sources"]
        groups = {"market", "data", "metric", "invest", "agent", "trade", "operations", "strategy", "midnight", "drawing"}
        result = {row["id"]: dict(row, source_digest=sources[row["source"]])
                  for row in map(json.loads, stream) if row["id"].partition(".")[0] in groups}
        for key in LESSONS:
            if key.partition(".")[0] in groups:
                result.setdefault(key, dict(id=key))
        return result


TOPICS = inventory()


def demo(key):
    return topic_lessons.lesson(TOPICS[key])["demo"]


def answer(key):
    return demo(key)["correct"]


def test_specific_examples_and_preserved_guides():
    assert len(TOPICS) == 104
    questions = set()
    for key, row in TOPICS.items():
        content = topic_lessons.lesson(row)
        exercise = content.pop("demo")
        if key in LESSONS:
            assert content == LESSONS[key]
        else:
            assert content["source"] == row["source"]
            assert content["example"] == exercise["pass_text"]
            assert content["near_miss"] == exercise["fail_text"]
        assert content["aliases"] and all(content[k].strip() for k in (
            "title", "market", "timeframe", "horizon", "summary", "rule", "example", "near_miss", "limits", "live"))
        assert 1 <= len(exercise["inputs"]) <= 10
        assert all(i["label"].strip() and i["value"].strip() for i in exercise["inputs"])
        assert len(exercise["steps"]) == 3 and all(v.strip() for v in exercise["steps"])
        assert all(exercise[k].strip() for k in ("unit", "pass_text", "fail_text", "check", "correct", "incorrect", "explain"))
        assert exercise["pass_text"] != exercise["fail_text"] and exercise["correct"] != exercise["incorrect"]
        questions.add(exercise["check"])
        exercise["steps"].clear()
        assert len(demo(key)["steps"]) == 3
    assert len(questions) == len(TOPICS)
    assert topic_lessons.lesson({"id": "agent.unreviewed"}) is None


def test_executable_sides_exact_scale_and_position_size():
    assert answer("data.ask") == str(paper_budget.executable(SimpleNamespace(ask=102), 1, 2))
    assert answer("data.bid") == str(paper_budget.executable(SimpleNamespace(bid=99), -1, 0))
    assert answer("data.spread") == f"{paper_budget.value({'scale': 100}, 5, 4)} paise"
    assert "USD 1,120" == answer("market.currency")
    assert paper_budget.value(dict(scale=100000), 112000, 1000) == 112000
    assert answer("market.pip") == f"{25 / 10:g}"
    assert answer("market.lot") == str(4500//1000)
    assert answer("market.ticks") == f"₹{(10160+5)/100:.2f}"
    assert answer("market.share") == f"₹{120*8}"
    assert answer("trade.sizing") == f"{100//(7*5)*5} shares"
    assert answer("trade.slippage") == f"{107-105+111-109} points"
    assert answer("trade.correlation") == "−1" and correlation([-1, 0, 1], [2, 0, -2]) == pytest.approx(-1)


def test_quote_age_clock_mapping_and_tick():
    identity = dict(identity="a"*64, provider="A", provider_symbol="TEST", mapping_version="b"*64)
    quote = dict(**identity, transport="CONNECTED", observed_ms=5000, received_ms=5010, bid=100, ask=105)
    item = dict(**identity, venue="NSE", symbol="TEST", reasons=[], tick_size=5,
                calendar=dict(segments=[(1000, 20000)], digest="clock"))

    def preview(at, **changes):
        return eligibility.evaluate(item, SimpleNamespace(**(quote | changes)), at, 0, True, "clock")

    assert not preview(15000)["reasons"]
    assert preview(15001)["reasons"] == ["STALE"]
    assert answer("operations.health") == f"{preview(15005)['age_ms']:,} ms"
    assert "MAPPING_CHANGED" in preview(15000, provider="B")["reasons"]
    assert "OUTSIDE_SESSION" in preview(20000)["reasons"]
    assert "OFF_TICK" in preview(15000, bid=102)["reasons"]
    assert answer("data.latency") == f"{1800-1250} ms"


def test_paper_gates_and_episode_counts():
    account = dict(currency="INR", min_rr_bps=20000)
    item = dict(currency="INR", scale=100, order_types=["MARKET"], venue="NSE", tick_size=1, quantity_step=1)
    quote = SimpleNamespace(ask=100, bid=99)
    req = SimpleNamespace(side="BUY", quantity=1, slippage=0, stop=90, target=122, fee_per_side=1)
    # Twelve units of loss after two one-unit fees require 24 net reward.
    with pytest.raises(paper_budget.Blocked, match="AFTER_COST_RR"):
        paper_budget.plan(account, item, req, quote, None, 0)
    req.target = 126
    assert paper_budget.plan(account, item, req, quote, None, 0)["effective_rr_bps"] == 20000
    assert answer("trade.rr") == f"{2*(10+1)+1} pips"
    assert "15.50" in demo("trade.partial")["pass_text"] and (5*100+5*220-50) == 1550
    rows = {n: dict(net=n, trigger="TIME", finished_ms=1) for n in (-3, 0, 2)}
    stats = paper_goals._stats([dict(reservations=rows)])
    assert stats["wins"] == 1
    assert paper_goals._check(stats, {"win_target": 1}, None, 3)[0] == "WIN_TARGET_REACHED"
    assert answer("trade.win_lock") == str(2-stats["wins"])


def filing(year, **values):
    stamp = datetime(year, 5, 10, tzinfo=UTC)
    return dict(kind="FILING", frequency="ANNUAL", scope="CONSOLIDATED", period=f"{year}-03-31",
                received_ms=int(stamp.timestamp()*1000)+86400000, published=stamp.isoformat(),
                id=str(year)*16, currency="INR", unit="PAISE", values=values)


def test_investment_time_cutoff_ratios_unknowns_and_units():
    prior = filing(2025, equity=80000)
    current = filing(2026, net_income=15000, equity=120000, operating_cash_flow=30000, capex=9000,
                     debt=45000, cash=17500)
    opts = dict(scope="CONSOLIDATED", market_cap=300000)
    previous = invest_metrics.metrics([current, prior], day="2026-05-10", **opts)
    assert previous["filing_id"] == prior["id"]
    view = invest_metrics.metrics([current, prior], day="2026-05-11", **opts)
    assert (view["net_debt"], view["free_cash_flow"], view["roe_bps"], view["pe_x100"]) == (27500, 21000, 1500, 2000)
    current["values"].update(capex=34000, cash=50000)
    changed = invest_metrics.metrics([current], day="2026-05-11", **opts)
    assert changed["roe_bps"] is None and answer("invest.roe") == "Unknown"
    assert changed["net_debt"] == -5000 and answer("invest.debt") == "−₹50"
    assert changed["free_cash_flow"] == -4000 and answer("invest.cash_flow") == "−₹40"
    assert answer("invest.earnings") == f"₹{750//30}"
    assert answer("invest.roce") == f"{75/500:.0%}"
    assert answer("invest.pe") == str(250//10)
    assert answer("invest.dividend") == f"₹{30*10/100:.2f}"
    assert answer("invest.split") == str(15*2)


def test_rebalance_round_toward_hold_and_flow_adjusted_performance():
    row = dict(quantity=2, price=6000, target_bps=2500, eligible=True)
    policy = dict(threshold_bps=100, fee_bps=0, fixed_fee=0)
    assert invest_rebalance._candidate(row, 100000, policy)["delta"] == 2
    short = invest_rebalance._candidate(dict(row, target_bps=1500), 100000, policy)
    assert short["reason"] == "WHOLE_SHARE_REQUIRED" and str(short["delta"]) == answer("invest.rebalance")
    assert invest_rebalance._weight(20000, 100000) == 2000
    points = [dict(day="2026-02-02", nav=100000, benchmark=100, flow=0),
              dict(day="2026-02-03", nav=115000, benchmark=103, flow=10000)]
    assert invest_metrics.performance(points)["excess_bps"] == 200
    points[-1]["benchmark"] = 106
    assert invest_metrics.performance(points)["excess_bps"] == -100 and answer("invest.benchmark").startswith("−1")


def test_overnight_financing_is_fx_only():
    state = dict(cash={"USD": dict(balance=1000, financing=0)})
    asset = dict(session="2026-01-23", venue="FX", price_scale=100000)
    position = dict(financing_per_day=-2, lots=[dict(quantity=1000)])
    gap = holdings_engine.amount(asset, 1000, -30)
    finance = holdings_engine._finance(state, asset, position, "2026-01-26")
    assert gap + finance == -36 and answer("strategy.swing") == "−36 cents"
    assert holdings_engine._finance(state, dict(asset, venue="NSE"), position, "2026-01-26") == 0


def test_completed_results_drawdown_and_denominators():
    def summary(*returns):
        return crt.summarize([dict(status="completed", r=r, points=0) for r in returns]+[dict(status="waiting")])

    assert summary(2, -1, 0, 1)["win_pct"] == 50
    assert answer("metric.hit_rate") == f"{summary(2, -1, 0, 1, 1)['win_pct']:g}%"
    assert summary(3, -1, 1, -1)["profit_factor"] == 2
    assert summary(3, 1)["profit_factor"] is None and answer("metric.profit_factor") == "Unavailable"
    assert summary(3, -1, -2, 1)["drawdown_r"] == 3
    assert answer("metric.drawdown") == f"{summary(3, -1, -2, 1, -2)['drawdown_r']:g}R"
    flat = summary(2, -1, -1, 1, 0)
    assert answer("metric.expectancy") == f"{flat['net_r']/flat['closed']:.2f}R"
    assert answer("metric.net") == f"₹{4*(105-100)}"


def test_agent_context_and_coverage_limits():
    assert candidate_rules._relative([2, 4, 5]) == "HIGHER"
    assert candidate_rules._relative([2, 4, 3]) == answer("agent.regime")
    points = [dict(parent=str(start), decision_ms=start, deadline_ms=end) for start, end in [(1, 5), (5, 7), (6, 9)]]
    assert len(list(agent_score._purge(points))) == 2
    points[-1]["decision_ms"] = 5
    assert str(len(list(agent_score._purge(points)))) == answer("metric.sample")
    assert agent_score.MIN_ADVANTAGE_BPS == 150-30-10-10
    assert answer("agent.rank") == str(150-40-10-10)
    assert agent_score._uncertainty({"A": (1, 235), "B": (1, 265)}, 2, 500) == 30
    assert answer("agent.uncertainty") == str(250-30)
    assert walk_forward.DRAWS == 8192
    assert answer("metric.walk_forward") == str(3*30)
    terms = dict(min_move=15, max_spread=None, peer=None)
    assert activation_rules.permits("NSE", 5, terms, 15)
    assert not activation_rules.permits("NSE", 5, terms, 10)
    assert answer("agent.promotion") == "3 ticks"


@pytest.mark.parametrize(("label", "net", "blocked", "quiz", "override"), [
    ("MISSED_WINNER", 5, "WIN_TARGET_REACHED", "agent.missed", {"parent_reserved": True}),
    ("AVOIDED_LOSS", -2, "ATTEMPT_LIMIT", "agent.avoided", {"reason": "RETRY_COOLDOWN"}),
])
def test_durable_and_neutral_outcomes(monkeypatch, label, net, blocked, quiz, override):
    # Hold the economic path fixed and change only the reason for the original block.
    monkeypatch.setattr(shadow_review.shadow_outcomes, "resolve",
                        lambda *args, **kw: dict(status=label, net=net, reason="TIME"))
    sample = dict(shadow=dict(plans={"BUY": {"example": True}}, deadline_ms=300,
                              version=shadow_review.shadow_plan.VERSION), status="BLOCKED", reason=blocked)
    base = dict(role="BASELINE", side="BUY", status="SIGNAL", id="A", version="v1")
    row = dict(sample=sample, result=dict(trials=[base]))
    assert shadow_review.grade(row, [])["status"] == label
    sample.update(override)
    assert shadow_review.grade(row, [])["status"] == answer(quiz)


def test_paired_sessions_structure_and_reclaim():
    ref = Bar(0, 102, 105, 100, 103, 1)
    assert crt_sessions.sweep(Bar(60, 102, 104, 99, 101, 1), ref) == 1
    assert crt_sessions.sweep(Bar(60, 102, 104, 99, 100, 1), ref) == 0
    assert crt_sessions.sweep(Bar(60, 102, 106, 99, 101, 1), ref) == 0
    assert crt_sessions.CLOCKS["London"] == (2, 5)
    assert crt_sessions.CLOCKS["NY AM"] == (7, 11)
    assert crt_phase7.PRE_NY_HOURS == 14
    low = lambda value: Bar(0, value, value, value, value, 1)
    assert crt_phase7.divergence(low(100), low(200), [low(98)], [low(201)], 1)["leader"] == "primary"
    assert crt_phase7.divergence(low(100), low(200), [low(98)], [low(199)], 1) is None
    prior = [Bar(i*60, 100, h, 99, 100, 1) for i, h in enumerate([101, 102, 110, 101, 102, 105, 102, 101])]
    assert crt.confirmation(prior, Bar(480, 103, 107, 102, 106, 1), 1, "MSS") == (105, 300)
    assert crt.confirmation(prior, Bar(480, 105, 107, 102, 106, 1), 1, "MSS") is None
    start, end = london_setup.session_window(int(datetime(2026, 7, 6, 10, tzinfo=UTC).timestamp()))
    opens = london_setup.decision_opens(start, end, end)
    assert len(opens) == 15 and opens[-1] == start + 13*60
    assert answer("strategy.london_setup") == "10:13"


def test_crt_level_zone_and_later_touch():
    first = Bar(0, 102, 110, 100, 105, 1)
    raid = Bar(60, 103, 108, 98, 103, 1)
    setup = crt.Setup(1, first, first, raid)
    assert (setup.target, setup.stop) == (110, 97)
    assert answer("strategy.crt_phase1") == str(crt.Setup(1, first, first, Bar(60, 103, 108, 96, 103, 1)).stop)
    for close, expected in [(104, 1), (103, 1), (102, 0)]:
        trio = [Bar(0, 99, 100, 98, 99, 1), Bar(60, 100, 106, 100, close, 1), Bar(120, 104, 106, 103, 104, 1)]
        zones = list(crt_entries.formations(trio, 60, {}))
        assert len(zones) == expected
        if expected:
            assert zones[0].entry == 103
    child = Bar(36000, 103, 105, 102, 104, 1)
    for formed in (36000, 36060):
        cases = dict(OB={}, FVG=dict(zone=dict(lower=100, upper=103, formed=formed)))
        touch = crt_confluence.parent_touch(cases, [child], 180, 1)
        assert (touch["touched"] if touch else None) == (36180 if formed == 36000 else None)
    assert crt_ranges.in_half(dict(first=first.record(), entry=105, direction="long"))
    assert not crt_ranges.in_half(dict(first=first.record(), entry=106, direction="long"))


def test_frozen_midnight_variants_and_sequencing():
    variants = {name: TOPICS["midnight."+name]["settings"]["variant"]
                for name in ("baseline", "strict", "sequential", "external", "context")}
    plan, gate = midnight_policy.plan("long", 110000, 109950, {}, variants["baseline"], 0)
    assert gate == "PASS" and plan["target"] == 110100
    assert answer("midnight.baseline") == f"{midnight_policy.plan('long', 110000, 109940, {}, variants['baseline'], 0)[0]['target']:,}"
    strict = variants["strict"]
    assert strict["spread_max_points"] == 15
    assert midnight_policy.plan("long", 100, 65, {"high": 160}, strict, 10)[1] == "PASS"
    assert midnight_policy.plan("long", 100, 65, {"high": 160}, strict, 11)[1] == "SPREAD_RISK"
    assert variants["context"]["context_seconds"] == 900 and variants["context"]["context_uses"] == 1
    assert variants["external"]["target_sources"] == ["d1_previous", "h4_17_21", "h4_21_01"]
    assert variants["sequential"]["reaction"] == "later_full_m15_first_touch_directional_fvg"
    sweep = dict(branch="long", sweep=dict(at=2*3600+6*60))
    minutes = {t: Bar(t, 100, 104, 99, 103, 1) for t in range(7200, 9000, 60)}
    touches = [dict(side="long", known=7200, lo=100, hi=102)]
    assert midnight_detector.reaction_at_close(sweep, 8100, minutes, touches) is None
    assert midnight_detector.reaction_at_close(sweep, 9000, minutes, touches)["at"] == 9000


def test_drawing_geometry_and_tool_anchor_counts():
    singles = {"entry", "stop", "target", "horizontal", "vertical", "text"}
    drawings = {k.split(".")[1]: row for k, row in TOPICS.items() if k.startswith("drawing.")}
    assert len(drawings) == 18
    for kind, row in drawings.items():
        assert int(row["settings"]["anchors"]) == (1 if kind in singles else 3 if kind == "risk-reward" else 2)
    assert "107.64" in demo("drawing.fib")["pass_text"]
    assert 120 + 0.618*(100-120) == pytest.approx(107.64)
    assert answer("drawing.fib") == f"{120+0.5*(100-120):.2f}"
    assert answer("drawing.risk-reward") == f"{abs(106-100)/abs(97-100):.2f} R"
    assert answer("drawing.measure") == "−1.00" and 97.5 - 98.5 == -1
    assert answer("drawing.price-range") == f"{105-101:+}"
    assert answer("drawing.time-range") == f"{abs(15-23)*60} seconds"
    assert answer("drawing.trend") == str((100+108)//2)
    assert answer("drawing.ray") == str(100+3*(104-100)//2)
