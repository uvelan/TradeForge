"""Public plan and journal regressions for PR 61 review findings 2 and 5."""
from copy import deepcopy
from io import BytesIO
import json
from zipfile import ZipFile

import numpy as np
import pytest

from research_backend.app.midnight_execution import simulate
from research_backend.app.midnight_market import Bar
from research_backend.app.strategy_midnight import RULES
from scripts import midnight_strategy_fixture as fx


def long_path(i):
    if i < 20:
        return 133032, 133040, 133028, 133032
    if i < 25:
        return 133038, 133047, 133034, 133040
    if i < 30:
        return 133060, 133069, 133052, 133065
    if i < 35:
        return 133076, (133110 if i == 31 else 133090), 133073, 133082
    if i < 41:
        return 133082, (133100 if i == 36 else 133090), 133077, 133080
    return {
        41: (133080, 133094, 133020, 133082),
        42: (133082, 133320, 133080, 133319),
        43: (133318, 133354, 133122, 133348),
    }.get(i, (133348, 133355, 133340, 133350))

def run_session(client, tmp_path, monkeypatch, side, variant):
    if side == "long":
        monkeypatch.setattr(fx, "m3", long_path)
    manifest = fx.write_fixture(tmp_path / "quotes")
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST", str(manifest))
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_QUOTES", str(manifest.parent))
    route = "/api/strategies/v1"
    definition = next(t["definition"] for t in client.get(route + "/templates").json() if t["id"] == "midnight-fvg")
    if variant == "baseline":
        definition.pop("effective_configuration")
        definition["variant"] = variant
    strategy = client.post(route, json=definition).raise_for_status().json()
    path = f'{route}/{strategy["strategy_id"]}/midnight-runs'
    run = client.post(path, json={"day": "2026-06-08", "symbol": "GBPUSD", "version": 1}).raise_for_status().json()
    case = next(c for c in run["cases"] if c["branch"] == side and c.get("decision")
                and any(e["state"] == "qualified" for e in c["events"]))
    draft = client.get("/api/midnight-strategy-plan/draft", params={
        "run_id": run["run_id"], "case_id": case["id"], "at": case["decision"],
    }).raise_for_status().json()
    return case, draft


def run_close(case, close_price, open_position):
    """Isolate the frozen execution predicate with a fixed closed bar and controlled quotes."""
    c = deepcopy(case)
    t = c["decision"]
    c["events"] = [{"at": t, "state": "qualified"}]
    c.pop("retest", None)
    short = c["branch"] == "short"
    entry = c["plan"]["entry"]
    resting_bid = entry - 10 if short else entry + 10
    fill_bid = entry if short else entry - 2
    ticks = []
    for sec in range(0, 181, 4):
        bid = fill_bid if open_position and sec == 0 else resting_bid
        ticks.append((1000 * (t + sec) + (1 if sec == 0 else 0), bid, bid + 2))
    minute = Bar(t + 120, close_price, close_price, close_price, close_price, 1)
    calendar = {"events": [], "coverage": [
        {"currency": k, "published": t - 5000, "start": t - 5000, "end": t + 5000} for k in ("GBP", "USD")
    ]}
    simulate([c], np.array(ticks), {minute.t: minute}, t + 3600, t + 180, RULES,
             RULES["variants"]["strict"], calendar)
    return c["events"][-1]


@pytest.mark.parametrize("side,entry,far,sweep,stop", [
    ("short", 133040, 133076, 133100, 133105),
    ("long", 133122, 133094, 133020, 133015),
])
def test_strict_thesis_matches_frozen_close_and_order_state(client, tmp_path, monkeypatch, side, entry, far, sweep, stop):
    case, draft = run_session(client, tmp_path, monkeypatch, side, "strict")
    source, plan = draft["strategy_evidence"], draft["plan"]
    assert case["entry_gap"]["known"] <= source["at"] and case["sweep"]["at"] <= source["at"]
    assert (source["entry"], source["stop"]) == (entry, stop)
    assert "thesis" in source, plan["invalidation"]
    rule = source["thesis"]
    assert rule["timeframe"] == "M3" and rule["price_basis"] == "BID"
    assert rule["close_operator"] == (">" if side == "short" else "<")
    assert rule["sweep_extreme"] == sweep and rule["far_gap_edge"] == far
    assert rule["open_position"] == "THESIS_EXIT" and rule["pending"] == "THESIS_INVALID"
    assert plan["invalidation"] == rule["invalidation"] and plan["management"] == rule["management"]
    for point in (far, sweep):
        assert f"{point / 100000:.5f}" in plan["invalidation"]
    assert f"{stop / 100000:.5f}" in plan["management"]
    assert ("strictly above" if side == "short" else "strictly below") in plan["invalidation"]
    edited = plan | {"invalidation": "Operator adjustment — keep original thesis visible.",
                     "stop": "1.33107" if side == "short" else "1.33013"}
    trade = client.post("/api/trades", json=edited).raise_for_status().json()
    assert client.post("/api/trades", json=edited).raise_for_status().json()["id"] == trade["id"]
    revised = edited | {"management": "Operator will review the position manually."}
    client.post(f'/api/trades/{trade["id"]}/revisions?expected_version=1', json=revised).raise_for_status()
    reopened = client.get("/api/trades/" + trade["id"]).raise_for_status().json()
    assert reopened["strategy_evidence"] == source
    assert [v["plan"] for v in reopened["versions"]] == [revised, edited]

    sign = 1 if side == "short" else -1
    for opened in (False, True):
        untouched = "filled" if opened else "order"
        assert run_close(case, far, opened)["state"] == untouched
        reason = "THESIS_EXIT" if opened else "THESIS_INVALID"
        assert run_close(case, far + sign, opened)["reason"] == reason
        # The sweep is further away: equality there has already crossed the gap edge.
        assert run_close(case, sweep, opened)["reason"] == reason
        # Isolate the other comparison without letting the gap boundary decide first.
        other = deepcopy(case)
        other["entry_gap"]["hi" if side == "short" else "lo"] = sweep + 2 * sign
        assert run_close(other, sweep, opened)["state"] == untouched
        assert run_close(other, sweep + sign, opened)["reason"] == reason


def test_baseline_draft_uses_arm_extreme_and_fixed_target(client, tmp_path, monkeypatch):
    case, draft = run_session(client, tmp_path, monkeypatch, "short", "baseline")
    rule = draft["strategy_evidence"]["thesis"]
    assert rule["stop_extreme"] == case["extreme"] == case["plan"]["stop"]
    assert "close_operator" not in rule and "far_gap_edge" not in rule
    assert "2R" in draft["plan"]["management"] and "stop" in draft["plan"]["invalidation"].lower()


def test_utf8_new_plan_labels(client, tmp_path, monkeypatch):
    _, draft = run_session(client, tmp_path, monkeypatch, "short", "strict")
    assert draft["plan"]["strategy"] == "Midnight FVG · Owner strict"
    assert draft["plan"]["context"] == "GBPUSD · New York session 2026-06-08 · fixture"


def test_utf8_journal_roundtrip(client):
    operator = "先に確認 — vérifier · मूल्य €"
    post = client.post("/api/journal", json={"kind": "CHART", "title": operator, "content": operator})
    entry = post.raise_for_status().json()
    journal = client.get("/api/journal/download").raise_for_status().content.decode("utf-8")
    assert "# Forex Intraday Trading — Master Learning Journal" == journal.splitlines()[0]
    assert f'## {entry["id"]} · {operator}' in journal.splitlines()
    assert operator in journal.splitlines()


def test_utf8_export_event_and_operator_roundtrip(client, plan):
    operator = "先に確認 — vérifier · मूल्य €"
    trade = client.post("/api/trades", json=plan | {"observation": operator}).raise_for_status().json()
    package = client.post("/api/ai/exports/" + trade["id"]).raise_for_status().json()["package_id"]
    archive = client.get("/api/ai/packages/" + package + "/download").raise_for_status()
    with ZipFile(BytesIO(archive.content)) as bundle:
        context = bundle.read("AI_CONTEXT.md").decode("utf-8")
        assert context.splitlines()[0] == "# TRADEFORGE · PRE-TRADE REVIEW"
        assert f'PLAN_CREATED — {trade["events"][0]["payload"]}' in context
        assert operator in context and json.loads(bundle.read("data/trade_plan.json"))["observation"] == operator
