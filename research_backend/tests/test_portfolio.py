from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from portfolio_fixture import BASE, LIMITS, install, seed

from research_backend.app import db, portfolio_routes
from research_backend.app.portfolio_routes import template

URL = "/api/paper/portfolios"
ORDER = {
    "symbol": "EURUSD",
    "side": "BUY",
    "kind": "MARKET",
    "stop_points": 100,
    "target_points": 200,
    "expiry_seconds": 45,
}
TICKS = [
    (0, 110000, 10),
    (1000, 110010, 10),
    (2000, 110070, 10),
    (3000, 110135, 10),
    (4000, 110050, 10),
    (5000, 110000, 10),
    (6000, 110250, 10),
]


def post(c, path, data):
    response = c.post(path, json=data)
    assert response.is_success, response.text
    return response.json()


def new(c, end=6000, **settings):
    body = {
        "name": "Offline test",
        "command_id": uuid4().hex,
        "symbols": ["EURUSD"],
        "start_ms": BASE,
        "end_ms": BASE + end,
        "limits": LIMITS,
    } | settings
    result = post(c, URL, body)
    assert result == post(c, URL, body)
    return URL + "/" + result["id"]


def act(c, path, action, **extra):
    body = dict(command_id=uuid4().hex, revision=c.get(path).json()["revision"], action=action, **extra)
    response = post(c, path + "/commands", body)
    assert response == post(c, path + "/commands", body)
    return c.get(path).json()["state"]


def run(c, path):
    act(c, path, "RUN")
    for _ in range(50):
        if not step():
            break
    return c.get(path).json()


step = portfolio_routes.step


@pytest.fixture(autouse=True)
def manual(monkeypatch):
    monkeypatch.setattr(portfolio_routes, "step", lambda: False)


def test_automated_fvg(client):
    seed()
    row = post(client, "/api/strategies/v1", template())
    path = new(client, 750000, versions=[row["version_id"]])
    result = run(client, path)
    assert result["state"]["status"] == "COMPLETE", result.get("error")
    history = client.get(path + "/events").json()
    assert result["state"]["closed"] >= 1, [(e["kind"], e.get("reason")) for e in history]
    first = next(e for e in history if e["kind"] == "ENTRY")
    assert first["origin"]["version"] == row["version_id"]
    assert first["ms"] > BASE + 11 * 60000
    assert post(client, path + "/audit", {})["reconciled"]


def test_long_fills_and_journal(client):
    install(ticks=TICKS)
    path = new(client)
    preview = post(client, path + "/preview?revision=0", ORDER)
    assert preview["quantity"] == 50000 and preview["risk"] == 5000
    state = act(client, path, "ORDER", order=ORDER)
    assert not state["positions"]
    state = act(client, path, "ADVANCE", seconds=1)
    assert state["positions"]["EURUSD"]["entry"] == 110020
    result = run(client, path)
    assert result["state"]["cash"] == 1_011_500
    assert result["state"]["closed"] == 1
    assert len(db.rows("SELECT * FROM journal_entries")) == 1
    assert not db.rows("SELECT * FROM plan_paper_events")
    assert post(client, path + "/audit", {})["fills"] == 2


@pytest.mark.parametrize(
    "side,kind,price,expected,exit_ms",
    [
        ("BUY", "LIMIT", 110005, 110000, 5000),
        ("SELL", "LIMIT", 110100, 110135, 3000),
        ("SELL", "STOP", 109990, 109990, 5000),
        ("BUY", "STOP", 110100, 110145, 3000),
        ("SELL", "MARKET", None, 110010, 1000),
    ],
)
def test_executable_side_and_first_touch(client, side, kind, price, expected, exit_ms):
    install(ticks=TICKS[:5] + [(5000, 109990, 10), TICKS[-1]])
    path = new(client)
    act(client, path, "ORDER", order=ORDER | {"side": side, "kind": kind, "price": price})
    result = run(client, path)
    fills = client.get(path + "/events?category=fills").json()
    assert len(fills) == 2
    entry = fills[-1]
    assert entry["price"] == expected and entry["ms"] == BASE + exit_ms
    assert result["state"]["cash"] == 1_000_000 + fills[0]["net"]
    assert post(client, path + "/audit", {})["reconciled"]


def test_time_break_even_partial_and_trailing(client):
    install(ticks=TICKS)
    path = new(client)
    act(
        client,
        path,
        "ORDER",
        order=ORDER
        | {"break_even_points": 50, "partial_points": 100, "partial_bps": 5000, "trailing_points": 60},
    )
    state = act(client, path, "ADVANCE", seconds=2)
    assert state["positions"]["EURUSD"]["stop"] == 110020
    state = act(client, path, "ADVANCE", seconds=1)
    assert state["positions"]["EURUSD"]["quantity"] == 25000
    assert state["positions"]["EURUSD"]["stop"] == 110075
    state = act(client, path, "ADVANCE", seconds=1)
    assert not state["positions"]
    fills = client.get(path + "/events?category=fills").json()
    assert [f["kind"] for f in fills] == ["CLOSE", "REDUCE", "ENTRY"]
    assert fills[0]["price"] == 110050 and fills[0]["reason"] == "STOP_LOSS"
    second = new(client)
    act(client, second, "ORDER", order=ORDER | {"time_seconds": 2})
    run(client, second)
    close = client.get(second + "/events?category=fills").json()[0]
    assert close["reason"] == "TIME_EXIT" and close["ms"] == BASE + 3000


def test_concurrent_submit_manual_reduce_and_close(client):
    install(ticks=TICKS)
    path = new(client)
    req = {"command_id": uuid4().hex, "action": "ORDER", "order": ORDER, "revision": 0}

    def send(body):
        return client.post(path + "/commands", json=body)

    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(send, [req, req]))
    assert all(r.status_code == 200 for r in replies)
    assert replies[0].json() == replies[1].json()
    assert send(req | {"action": "ORDER", "order": ORDER | {"side": "SELL"}}).status_code == 409
    assert send(req | {"command_id": uuid4().hex}).status_code == 409
    state = act(client, path, "ADVANCE", seconds=1)
    key = state["positions"]["EURUSD"]["order_id"]
    act(client, path, "EXIT", order_id=key, quantity=10000)
    state = act(client, path, "ADVANCE", seconds=1)
    assert state["positions"]["EURUSD"]["quantity"] == 40000
    act(client, path, "EXIT", order_id=key)
    state = act(client, path, "ADVANCE", seconds=1)
    assert not state["positions"] and state["closed"] == 1
    assert post(client, path + "/audit", {})["fills"] == 3


def test_pending_cancellation_expiry_and_reprice(client):
    install(ticks=TICKS)
    path = new(client)
    pending = ORDER | {"kind": "LIMIT", "price": 109000}
    state = act(client, path, "ORDER", order=pending)
    act(client, path, "CANCEL", order_id=state["orders"]["EURUSD"]["order_id"])
    act(client, path, "ORDER", order=pending | {"expiry_seconds": 1})
    act(client, path, "ADVANCE", seconds=2)
    assert client.get(path + "/events").json()[0]["reason"] == "EXPIRED"
    act(client, path, "ORDER", order=ORDER | {"kind": "STOP", "price": 109000})
    assert "already crossed" in client.get(path + "/events").json()[0]["reason"]
    assert post(client, path + "/audit", {})["fills"] == 0


def test_portfolio_budget_and_spread_rechecked_at_fill(client):
    install(ticks=TICKS)
    install("GBPUSD", TICKS)
    path = new(client, symbols=["GBPUSD", "EURUSD"], limits=LIMITS | {"portfolio_bps": 51})
    for symbol in ["GBPUSD", "EURUSD"]:
        act(client, path, "ORDER", order=ORDER | {"symbol": symbol})
    state = act(client, path, "ADVANCE", seconds=1)
    assert list(state["positions"]) == ["EURUSD"]
    assert client.get(path + "/events").json()[0]["kind"] == "REJECT"
    second = new(client, symbols=["EURUSD", "GBPUSD"])
    for symbol in ["GBPUSD", "EURUSD"]:
        act(client, second, "ORDER", order=ORDER | {"symbol": symbol})
    state = act(client, second, "ADVANCE", seconds=1)
    assert len(state["positions"]) == 2
    assert run(client, second)["state"]["closed"] == 2
    assert post(client, second + "/audit", {})["fills"] == 4


@pytest.mark.parametrize("cap,reason", [("daily_bps", "DAILY_LOSS"), ("drawdown_bps", "DRAWDOWN")])
def test_gap_through_stop_halts_and_charges_both_sides(client, cap, reason):
    install(ticks=[TICKS[0], TICKS[1], (2000, 109700, 10), TICKS[-1]])
    path = new(client, limits=LIMITS | {cap: 50, "slippage_points": 2, "fee_cents_per_lot": 350})
    act(client, path, "ORDER", order=ORDER)
    state = act(client, path, "ADVANCE", seconds=2)
    assert state["halt"] == reason and state["status"] == "HALTED"
    fills = client.get(path + "/events?category=fills").json()
    assert fills[0]["price"] == 109698 and fills[1]["price"] == 110022
    assert state["fees"] == sum(f["fee"] for f in fills) > 0
    assert state["cash"] == 1_000_000 + fills[0]["net"]
    assert post(client, path + "/audit", {})["reconciled"]


def test_no_gap_bypass_or_client_quotes(client):
    install(ticks=[TICKS[0], (60001, 110001, 10)])
    payload = {
        "command_id": uuid4().hex,
        "name": "gapped",
        "symbols": ["EURUSD"],
        "start_ms": BASE,
        "end_ms": BASE + 60001,
        "limits": LIMITS,
    }
    assert client.post(URL, json=payload).status_code == 409
    for bad in [
        {"quotes": TICKS},
        {"symbols": ["USDJPY"]},
        {"recording_id": "unverified"},
        {"end_ms": BASE},
        {"limits": LIMITS | {"leverage": True}},
    ]:
        assert client.post(URL, json=payload | bad).status_code == 422
    assert not db.rows("SELECT * FROM paper_sessions")


def test_halt_restart_and_immutable_evidence(client):
    import sqlite3

    install(ticks=TICKS)
    path = new(client)
    act(client, path, "ORDER", order=ORDER)
    act(client, path, "ADVANCE", seconds=1)
    act(client, path, "HALT")
    db.initialize()
    assert step()
    state = client.get(path).json()["state"]
    assert state["status"] == "HALTED" and not state["positions"]
    assert post(client, path + "/audit", {})["fills"] == 2
    for name in ("paper_blocks", "paper_sessions", "paper_events", "paper_commands"):
        with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM " + name)


def test_failed_commit_rolls_back_and_retries(client):
    install(ticks=TICKS)
    path = new(client)
    act(client, path, "ORDER", order=ORDER)
    act(client, path, "RUN")
    with db.transaction() as conn:
        conn.execute("""CREATE TRIGGER fail_paper BEFORE INSERT ON paper_events WHEN new.kind='CLOSE'
          BEGIN SELECT RAISE(ABORT,'simulated write error'); END""")
    assert not step()
    snap = client.get(path).json()
    assert snap["error"] and snap["revision"] == 2 and snap["state"]["cursor"] == BASE
    assert not db.rows("SELECT * FROM journal_entries")
    with db.transaction() as conn:
        conn.execute("DROP TRIGGER fail_paper")
    act(client, path, "RETRY")
    assert step()
    assert post(client, path + "/audit", {})["fills"] == 2
    assert len(db.rows("SELECT * FROM journal_entries")) == 1


def test_pause_can_cross_only_automatic_advances(client):
    seed()
    path = new(client, 750000)
    act(client, path, "RUN")
    assert step() and step()
    pause = {"command_id": uuid4().hex, "action": "PAUSE", "revision": 1}
    assert post(client, path + "/commands", pause)["revision"] == 4
    assert not step()
    assert (
        client.post(
            path + "/commands", json=pause | {"command_id": uuid4().hex, "action": "HALT"}
        ).status_code
        == 409
    )
    assert post(client, path + "/audit", {})["reconciled"]


def test_spread_risk_and_pending_recheck(client):
    install(ticks=[TICKS[0], (1000, 110010, 40), TICKS[-1]])
    path = new(client)
    act(client, path, "ORDER", order=ORDER)
    state = act(client, path, "ADVANCE", seconds=1)
    assert not state["positions"] and not state["orders"]
    assert client.get(path + "/events").json()[0]["reason"] == "Spread cap exceeded"
    assert post(client, path + "/audit", {})["fills"] == 0


def test_two_process_open_position_recovery(client):
    import os
    import subprocess
    import sys
    from pathlib import Path

    install(ticks=TICKS)
    path = new(client)
    act(client, path, "ORDER", order=ORDER)
    open_state = act(client, path, "ADVANCE", seconds=1)
    assert open_state["positions"]["EURUSD"]["quantity"] == 50000
    act(client, path, "RUN")
    command = """import sys
from pathlib import Path
from research_backend.app import db,portfolio_routes,domain
db.DATABASE=Path(sys.argv[1])
domain.JOURNAL_DIR=db.DATABASE.parent/'journal'
domain.JOURNAL_FILE=domain.JOURNAL_DIR/'Forex Intraday Trading - Master Learning Journal.md'
db.initialize()
assert portfolio_routes.step()
"""
    subprocess.run(
        [sys.executable, "-c", command, str(db.DATABASE)],
        check=True,
        timeout=60,
        env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2])),
    )
    assert not step()
    assert post(client, path + "/audit", {})["fills"] == 2
    assert len(db.rows("SELECT * FROM journal_entries")) == 1


def test_duplicate_worker_and_checkpoint_tamper(client):
    install(ticks=TICKS)
    path = new(client)
    act(client, path, "ORDER", order=ORDER)
    act(client, path, "RUN")
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: step(), range(2)))
    assert post(client, path + "/audit", {})["fills"] == 2
    assert len(db.rows("SELECT * FROM journal_entries")) == 1
    with db.transaction() as conn:
        conn.execute("UPDATE paper_progress SET chain='altered'")
    assert client.get(path).status_code == 409
    assert client.post(path + "/audit", json={}).status_code == 409


def test_no_recording_strategy_authority(client):
    from research_backend.app.automation_template import starter

    seed()
    version = post(client, "/api/strategies/v1", starter())
    body = {
        "name": "wrong feed",
        "command_id": uuid4().hex,
        "symbols": ["EURUSD"],
        "start_ms": BASE,
        "end_ms": BASE + 700000,
        "limits": LIMITS,
        "versions": [version["version_id"]],
    }
    assert client.post(URL, json=body).status_code == 409
    assert db.rows("SELECT * FROM paper_sessions") == []


def test_equal_timestamp_ordinal_and_causal_market_entry(client):
    install(ticks=[TICKS[0], (0, 110020, 10), (1000, 110040, 10), (1000, 110050, 10), TICKS[-1]])
    path = new(client)
    assert client.get(path).json()["state"]["quotes"]["EURUSD"]["bid"] == 110020
    act(client, path, "ORDER", order=ORDER)
    state = act(client, path, "ADVANCE", seconds=1)
    assert state["positions"]["EURUSD"]["entry"] == 110050
    assert state["quotes"]["EURUSD"]["bid"] == 110050
    assert post(client, path + "/audit", {})["fills"] == 1


def test_initial_quote_keeps_all_same_time_candle_observations(client):
    import json

    install(ticks=[(0, 110040, 10), (0, 110000, 10)] + [(i * 30000, 110010, 10) for i in range(1, 15)])
    version = post(client, "/api/strategies/v1", template())
    path = new(client, 420000, versions=[version["version_id"]])
    act(client, path, "ADVANCE", seconds=60)
    state = json.loads(db.one("SELECT payload FROM paper_progress")["payload"])
    opening = state["minutes"]["EURUSD"][str(BASE // 60000)]
    assert opening["count"] == 3
    assert opening["bid"] == {"open": 1.10040, "high": 1.10040, "low": 1.10, "close": 1.10010}
    assert post(client, path + "/audit", {})["reconciled"]


def test_margin_restricts_sizing_and_unfunded_rejects(client):
    install(ticks=TICKS)
    path = new(client, limits=LIMITS | {"leverage": 1})
    preview = post(client, path + "/preview?revision=0", ORDER)
    assert preview["quantity"] == 9000 and preview["margin"] < LIMITS["capital_cents"]
    small = new(client, limits=LIMITS | {"leverage": 1, "capital_cents": 10000})
    act(client, small, "ORDER", order=ORDER)
    assert client.get(small + "/events").json()[0]["kind"] == "REJECT"
    assert post(client, small + "/audit", {})["fills"] == 0
