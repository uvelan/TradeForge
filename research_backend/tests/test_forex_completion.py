"""Acceptance cases for the offline release, using controlled sources only."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from uuid import uuid4

import pytest
from test_arrival_capture import (
    candle,
    capture_scope,
    frozen,
    observe,
    provider,
    seal,
    worker,
)
from test_forward import tape as tape  # noqa: PLC0414
from test_forward_review import finish, post, review
from test_recording_watch import record as recording

from research_backend.app import db, domain, execution_studies, recording_watch
from research_backend.app.portfolio_risk import DAY
from research_backend.app.strategy_midnight_runs import NY
from scripts.midnight_strategy_fixture import write_fixture

ENGINE = "/api/market/engine/sessions/"
STUDIES = "/api/paper/execution-studies"


def test_assessment_uses_only_proven_earlier_results(client, plan, monkeypatch):
    for day in range(1, 6):
        monkeypatch.setattr(
            domain, "utc_now", lambda day=day: f"2025-01-0{day}T12:00:00.000Z"
        )
        uid = post(
            client,
            "/api/trades",
            plan
            | (
                {"direction": "SELL", "stop": "1.086", "target": "1.080"}
                if day == 5
                else {}
            ),
        )["id"]
        post(client, f"/api/trades/{uid}/close", {"pnl_usd": "-50", "result_r": "-1"})
    data = post(
        client,
        "/api/risk/assess",
        plan | {"knowledge_cutoff_utc": "2025-01-04T17:30:00+05:30"},
    )
    assert data["matches"] == 3 and data["wins"] == 0 and float(data["mean_r"]) == -1
    assert any("Three recent" in t for t in data["feedback"])
    assert data["sizing"]["maximum_planned_loss_usd"] == "50.00"
    assert not data["order_routing"]
    assert (
        client.post(
            "/api/risk/assess", json=plan | {"knowledge_cutoff_utc": "2025-01-04"}
        ).status_code
        == 422
    )
    assert (
        client.post("/api/risk/assess", json=plan | {"equity_usd": "1e-80"}).status_code
        == 422
    )
    assert not db.rows("select * from journal_entries")


def test_match_requires_all_five_plan_dimensions(client, plan, monkeypatch):
    monkeypatch.setattr(domain, "utc_now", lambda: "2025-01-01T12:00:00.000Z")
    matched = None
    for update in (
        {"strategy": plan["strategy"].swapcase()},
        {"symbol": "GBPUSD"},
        {"direction": "SELL", "stop": "1.086", "target": "1.080"},
        {"timeframe": "M15"},
        {"session": "ASIA"},
        {"strategy": "other setup"},
    ):
        uid = post(client, "/api/trades", plan | update)["id"]
        post(client, f"/api/trades/{uid}/close", {"pnl_usd": "-50", "result_r": "-1"})
        if matched is None:
            matched = uid
        data = post(client, "/api/risk/assess", plan | {"knowledge_cutoff_utc": "2025-01-02T00:00:00Z"})
        assert data["matches"] == 1
        assert data["history"][0]["trade_id"] == matched


def test_assessment_never_manufactures_sample(client, plan):
    data = post(client, "/api/risk/assess", plan | {"context": plan["trigger"]})
    assert not data["checks"][0]["passed"] and not data["checks"][1]["passed"]
    assert data["history"] == [] and data["mean_r"] is None
    assert not db.rows("select * from trades")


def test_cutoff_drill_locks_the_answer_and_reopens(client, monkeypatch):
    key = recording(monkeypatch, [1.01, 1.02, 1.03, 1.02, 1.01, 1.04, 1.09, 1.08])
    root = ENGINE + key
    q = client.get(root + "/drill?symbol=EURUSD").json()
    assert (
        len(q["slots"]) == 6
        and q["result"] is None
        and q["slots"][-1]["bid"]["close"] == 1.04
    )
    assert "1.09" not in str(q)
    data = {
        "symbol": "EURUSD",
        "offset": 0,
        "choice": "INSIDE",
        "reasoning": "I used the previous high.",
        "digest": q["digest"],
    }
    assert client.post(root + "/drill", json=data | {"offset": 1}).status_code == 409
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda _: post(client, root + "/drill", data), range(2))
    assert a == b and a["result"]["answer"] == "ABOVE"
    assert a["result"]["following"]["bid"]["close"] == 1.09
    assert (
        client.post(root + "/drill", json=data | {"choice": "ABOVE"}).status_code == 409
    )
    assert client.get(root + "/drill?symbol=EURUSD").json() == a
    assert len(db.rows("SELECT * FROM journal_entries where kind='CHART'")) == 1
    assert client.get(root + "/drill?symbol=GBPUSD").status_code == 409
    audit = client.get(root + "/quality").json()
    assert audit["symbols"][0]["gaps_over_30s"] == 7
    assert audit["symbols"][1]["ticks"] == 0 and audit["symbols"][1]["flagged"]
    assert not audit["complete_feed_verified"] and not audit["strict_arrivals"]


@pytest.mark.parametrize("minutes", [2, 3, 10])
def test_longer_intervals_and_missing_minutes(client, monkeypatch, minutes):
    key = recording(monkeypatch, [1.01, None] + [1.02] * 20)
    response = client.get(ENGINE + key + "/frame?timeframe=M" + str(minutes))
    assert response.status_code == 200
    slots = response.json()["lanes"][0]["slots"]
    assert any(s["status"] == "PARTIAL" for s in slots)
    assert any(
        s["minutes_with_ticks"] == minutes and s["status"] == "OBSERVED" for s in slots
    )


def test_reclaim_and_engulfing_exclude_ambiguous_crossings():
    def bar(o, h, l, c):
        return {"open_ms": 0, "bid": {"open": o, "high": h, "low": l, "close": c}}

    ref = bar(9, 10, 7, 8)
    rule = recording_watch.Rule(
        kind="RECLAIM", name="range", symbol="AUDUSD", frame="M3"
    )
    assert recording_watch.evaluate(rule, [ref, bar(8, 9, 6, 8)])[0] == "UP"
    assert recording_watch.evaluate(rule, [ref, bar(8, 11, 6, 8)]) is None
    assert recording_watch.evaluate(rule, [ref, bar(8, 11, 8, 10)]) is None
    rule = recording_watch.Rule(kind="ENGULF", name="body", frame="M10")
    assert recording_watch.evaluate(rule, [ref, bar(7, 10, 6, 10)])[0] == "UP"
    assert recording_watch.evaluate(rule, [ref, bar(8, 10, 6, 10)]) is None


def test_exact_pair_rejects_unsealed_and_future(client):
    obj = worker(symbols=["EURUSD", "GBPUSD"])
    feeds = []
    scopes = {}
    for i in range(15):
        obj.clock.now = 61000 + i * 60000
        for symbol in obj.config.symbols:
            status = observe(obj, provider([candle(i * 60)]), symbol)
            scopes[symbol] = capture_scope(status, symbol)
    for scope in scopes.values():
        manifest = seal(scope, 0, 900, 910, obj.config.calendar)
        feeds.append(
            frozen(scope, manifest, 910).model_dump(
                exclude={"cutoff", "availability_mode", "frozen"}
            )
        )
    url = "/api/market/arrival/exact-pair"
    body = {"primary": feeds[0], "comparison": feeds[1], "cutoff": 910}
    assert client.post(url, json=body | {"cutoff": 911}).status_code == 409
    assert client.post(url, json=body | {"cutoff": 899}).status_code == 409
    assert (
        client.post(
            url, json=body | {"primary": feeds[0] | {"arrival_manifest": None}}
        ).status_code
        == 422
    )
    result = post(client, url, body)
    assert (
        result["evidence"]["alignment_bars"] == 0
        and result["evidence"]["availability_mode"] == "STRICT_RECORDED"
    )
    assert not result["order_routing"]


def test_batch_never_reaches_live_path(client, tmp_path, monkeypatch):
    manifest = write_fixture(tmp_path / "market-fixture")
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST", str(manifest))
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_QUOTES", str(manifest.parent))
    monkeypatch.setattr(
        "research_backend.app.strategy_midnight_runs.observe_live",
        lambda *_: pytest.fail("terminal reached"),
    )
    root = "/api/strategies/v1"
    template = next(
        i["definition"]
        for i in client.get(root + "/templates").json()
        if i["id"] == "midnight-fvg"
    )
    saved = post(client, root, template)
    url = root + "/" + saved["strategy_id"] + "/midnight-batch"
    req = {
        "version": 1,
        "symbols": ["GBPUSD"],
        "start": "2026-06-08",
        "end": "2026-06-08",
    }
    today = datetime.now(NY).date().isoformat()
    assert (
        client.post(url, json=req | {"start": today, "end": today}).status_code == 422
    )
    assert (
        client.post(url, json=req | {"symbols": ["GBPUSD", "GBPUSD"]}).status_code
        == 422
    )
    data = post(client, url, req)
    assert data == post(client, url, req) and data["sessions"][0]["cases"] > 0
    assert len(db.rows("select * from strategy_midnight_runs")) == 1
    assert not db.rows("select * from trades")

    original = manifest.read_bytes()
    manifest.write_bytes(original + b" ")
    assert client.post(url, json=req).status_code == 409
    assert len(db.rows("select * from strategy_midnight_runs")) == 1
    manifest.write_bytes(original)
    assert post(client, url, req) == data


def test_batch_date_and_symbol_binding(monkeypatch):
    # Isolate scheduling from market evaluation. Actual archive replay is a separate job.
    from datetime import date
    from fastapi import HTTPException
    from research_backend.app import research_batches as batches

    service = batches.midnight
    days = [date(2026, 5, 1), date(2026, 5, 31)]
    monkeypatch.setattr(service, "SPLITS", dict.fromkeys(days))
    pin = {"id": "pinned"}
    monkeypatch.setattr(service, "input_kind", lambda _: "fixture")
    monkeypatch.setattr(service, "ready_version", lambda *_: {
        "version_id": "v1", "definition": {"input_pin": pin},
    })
    calls = []

    def evaluate(_, request):
        calls.append((request.symbol, request.day))
        return {"symbol": request.symbol, "day": request.day.isoformat(),
                "version_id": "v1", "input_pin": pin, "cases": [],
                "run_id": f"{request.symbol}-{request.day}",
                "summary": {"complete": True, "quotes": 5 if request.symbol == "GBPUSD" else 7}}

    monkeypatch.setattr(service, "historical_run", evaluate)
    spec = batches.Batch(version=1, symbols=["GBPUSD", "AUDUSD"], start=days[0], end=days[1])
    mixed = batches.run_batch("s", spec)
    assert len({row["run_id"] for row in mixed["sessions"]}) == 4
    assert mixed == batches.run_batch("s", spec.model_copy(update={"symbols": spec.symbols[::-1]}))
    for symbol in spec.symbols:
        separate = batches.run_batch("s", spec.model_copy(update={"symbols": [symbol]}))
        assert separate["sessions"] == [r for r in mixed["sessions"] if r["symbol"] == symbol]
    count = len(calls)
    with pytest.raises(HTTPException) as exc:
        batches.run_batch("s", spec.model_copy(update={"end": date(2026, 6, 1)}))
    assert exc.value.status_code == 422 and len(calls) == count
    for mismatch in ({"version_id": "v2"}, {"input_pin": {"id": "other"}}):
        monkeypatch.setattr(service, "historical_run", lambda key, body: evaluate(key, body) | mismatch)
        with pytest.raises(HTTPException) as exc:
            batches.run_batch("s", spec)
        assert exc.value.status_code == 409


def test_exit_stress_limits_capacity_and_reproduces(tape, client):
    key = finish(tape, client)
    original = review(client, key)
    t = original["trades"][0]
    payload = {
        "run": key,
        "seq": t["seq"],
        "chain": original["sessions"][0]["receipt"]["chain"],
    }
    same = post(client, STUDIES, payload)
    assert same["report"]["delta"] == 0
    assert post(client, STUDIES, payload) == same
    assert client.get(STUDIES + "/" + same["digest"]).json() == same
    assert len(client.get(STUDIES, params={"run": key, "seq": t["seq"]}).json()) == 1
    model = post(client, STUDIES, payload | {"extra_slippage": 2, "extra_fee": 100})
    assert model["report"]["delta"] == -150
    partial = post(client, STUDIES, payload | {"capacity": 10000})
    assert partial["report"]["net"] is None and partial["report"]["remaining"] == 40000
    assert client.post(STUDIES, json=payload | {"chain": "0" * 64}).status_code == 409
    assert client.post(STUDIES, json=payload | {"capacity": 101}).status_code == 422
    assert review(client, key) == original


@pytest.mark.parametrize("direction", ["BUY", "SELL"])
def test_stop_only_activates_next_tick_and_rollover_once(direction):
    d = 1 if direction == "BUY" else -1
    entry = {
        "ms": DAY - 2,
        "price": 100000,
        "fee": 0,
        "quantity": 10000,
        "side": direction,
        "stop": 100000 - 100 * d,
        "target": 100000 + 200 * d,
    }
    t = {
        "net": 0,
        "fills": [
            entry,
            {"quote": {"sequence": 4}, "quantity": 10000, "reason": "EXIT"},
        ],
    }
    ticks = []
    for i, offset in enumerate([30, 5, 0, 0], 1):
        bid = 100000 + d * offset - (10 if d == -1 else 0)
        ticks.append(
            {
                "symbol": "EURUSD",
                "market_utc_ms": DAY + i - 2,
                "received_utc_ms": DAY + i - 2,
                "ordinal": 0,
                "sequence": i,
                "bid": bid / 100000,
                "ask": (bid + 10) / 100000,
            }
        )
    config = execution_studies.Scenario(
        run="FW-" + uuid4().hex,
        seq=1,
        chain="0" * 64,
        trailing=10,
        rollover_minute=0,
        financing=200,
    )
    data = execution_studies.replay(
        config, t, {"slippage_points": 0, "fee_cents_per_lot": 0}, ticks
    )
    assert (
        data["fills"][0]["sequence"] == 2
        and data["financing"] == 20
        and data["net"] == 30
    )


def test_historical_tightening_is_fenced_reproducible_and_cannot_widen(client):
    from test_portfolio import ORDER, TICKS, act, install, new

    install(ticks=TICKS)
    path = new(client)
    act(client, path, "ORDER", order=ORDER)
    state = act(client, path, "ADVANCE", seconds=1)
    p = state["positions"]["EURUSD"]
    request = {
        "command_id": uuid4().hex,
        "action": "TIGHTEN",
        "revision": 2,
        "order_id": p["order_id"],
    }
    for stop, target in (
        (p["stop"] - 1, p["target"]),
        (p["stop"], p["target"] + 1),
        (110010, p["target"]),
    ):
        assert (
            client.post(
                path + "/commands",
                json=request | {"protection": {"stop": stop, "target": target}},
            ).status_code
            == 409
        )
    pending = act(
        client,
        path,
        "TIGHTEN",
        order_id=p["order_id"],
        protection={"stop": 109990, "target": 110060},
    )
    assert pending["positions"]["EURUSD"]["target"] == p["target"]
    state = act(client, path, "ADVANCE", seconds=1)
    assert state["closed"] == 1 and not state["positions"]
    assert post(client, path + "/audit", {})["fills"] == 2


def test_queued_trailing_improvement_survives_pending_manual_stop(tape, client):
    from test_forward import ORDER, ROOT, control, store

    tape.start()
    path = ROOT + "/" + post(client, ROOT, tape.config())["id"]
    key = path.rsplit("/", 1)[1]
    order = ORDER | {"trailing_points": 30, "break_even_points": 50}
    post(client, path + "/commands", control("ORDER", order=order))
    tape.add()
    assert store.step(key)
    position = client.get(path).json()["state"]["positions"]["EURUSD"]
    tape.now += 500
    request = control("TIGHTEN", 1, order_id=position["order_id"],
                      protection={"stop": 109960, "target": 110180})
    post(client, path + "/commands", request)
    # The fixture's next market timestamp precedes the request by 400 ms.
    for bid, target in ((110100, 110210), (110090, 110180)):
        tape.add(bid)
        assert store.step(key)
        active = client.get(path).json()["state"]["positions"]["EURUSD"]
        assert (active["stop"], active["target"]) == (110070, target)
    tape.add(110065)
    assert store.step(key)
    assert post(client, path + "/audit", {})["cash"] == 1002750


def test_forward_tightening_skips_pre_request_ticks(tape, client):
    from test_forward import ORDER, ROOT, control, store

    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    path = ROOT + "/" + key
    post(client, path + "/commands", control("ORDER", order=ORDER))
    tape.add()
    assert store.step(key)
    p = client.get(path).json()["state"]["positions"]["EURUSD"]
    tape.now += 500
    req = control(
        "TIGHTEN",
        1,
        order_id=p["order_id"],
        protection={"stop": 109990, "target": 110120},
    )
    assert post(client, path + "/commands", req) == post(
        client, path + "/commands", req
    )
    tape.add(109980)
    assert store.step(key)
    pending = client.get(path).json()["state"]["positions"]["EURUSD"]
    assert pending["stop"] == p["stop"] and pending["protection"]["stop"] == 109990
    tape.add(109980)
    assert store.step(key)
    assert client.get(path).json()["state"]["closed"] == 1
    assert post(client, path + "/audit", {})["cash"] == 998500


def test_study_excludes_quotes_rejected_by_worker_clock(tape, client):
    from test_forward import ROOT, ORDER, control, store, rec

    tape.start()
    key = post(client,ROOT,tape.config())["id"]
    post(client, f"{ROOT}/{key}/commands",control("ORDER",order=ORDER))
    tape.add()
    assert store.step(key)
    # In-order stop crossing, committed on time but consumed over 30 seconds late.
    tape.add(109800)
    tape.now += 16000
    assert store.step(key)
    assert client.get(f"{ROOT}/{key}").json()["state"]["halt"] == "STALE_FEED"
    for _ in range(4):
        tape.add(110030)
        store.step(key)
        if client.get(f"{ROOT}/{key}").json()["state"]["status"] == "HALTED":
            break
    rec.finish(tape.key,"STOPPED")
    result = review(client,key)
    trade, = result["trades"]
    study = post(client,STUDIES,dict(run=key,seq=trade["seq"],chain=result["sessions"][0]["receipt"]["chain"]))
    assert study["report"]["delta"] == 0
    assert study["report"]["fills"][0]["sequence"] == trade["fills"][-1]["quote"]["sequence"]


def test_paper_outcomes_do_not_consume_manual_slots(plan):
    import json
    import sqlite3
    from contextlib import closing
    from types import SimpleNamespace
    from research_backend.app.plan_assessment import prior

    with closing(sqlite3.connect(":memory:")) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript("""CREATE TABLE trade_outcomes(trade_id,recorded_at,result_r);
            CREATE TABLE plan_versions(trade_id,version,payload,created_at);
            CREATE TABLE plan_paper_events(trade_id);""")
        for i in range(503):
            conn.execute("INSERT INTO trade_outcomes VALUES(?,?,?)",(i,i,"1"))
            conn.execute("INSERT INTO plan_versions VALUES(?,?,?,?)",(i,1,json.dumps(plan),0))
            if i>=3:
                conn.execute("INSERT INTO plan_paper_events VALUES(?)",(i,))
        assert len(prior(conn,SimpleNamespace(**plan),504)) == 3
