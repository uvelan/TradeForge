"""Synthetic broker, learning schedule and Forward Review integration."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from research_backend.app import coach, db, domain
from research_backend.tests.test_forward import tape as tape  # noqa: PLC0414
from research_backend.tests.test_forward_review import (
    LESSONS,
    finish,
    lesson,
    post,
    review,
)
from tradeforge.broker_contracts import Side
from tradeforge.simulated_broker import Scenario, simulate

COACH = "/api/learning/coach"
BROKER = "/api/learning/broker-exercises"
ROUTE = COACH + "/context/attempts"


def exercise(scenario="SPLIT", **changes):
    return {
        "request_id": uuid4().hex,
        "scenario": scenario,
        "symbol": "EURUSD",
        "side": "BUY",
        "units": 3000,
    } | changes


def answer(client, key="context", correct=True):
    card = next(s for s in client.get(COACH).json()["skills"] if s["skill"] == key)
    case = coach.COURSE[key].cases[card["revision"] % 2]
    index = card["choices"].index(case.choices[case.answer])
    return {
        "request_id": uuid4().hex,
        "revision": card["revision"],
        "prompt_id": card["prompt_id"],
        "choice": "AB"[index if correct else 1 - index],
        "reasoning": "I checked the evidence at the cutoff.",
        "confidence": "HIGH",
    }


def test_all_skills_hide_feedback_and_advance(client):
    data = client.get(COACH).json()
    assert len(data["skills"]) == 11
    assert data["reviews"] == []
    for card in data["skills"]:
        assert not {"answer", "expected", "feedback", "reasoning"} & card.keys()
        key = card["skill"]
        url = COACH + "/" + key + "/attempts"
        first = post(client, url, answer(client, key))
        assert first["correct"] and first["level"] == 1 and first["feedback"]
        second = post(client, url, answer(client, key, False))
        assert (
            not second["correct"]
            and second["level"] == 0
            and second["total_correct"] == 1
        )
        assert second["prompt"]["evidence"] != first["prompt"]["evidence"]
        assert client.get(COACH + "/" + key + "/history?before=2").json() == [first]
    assert len(db.rows("SELECT * FROM journal_entries WHERE kind='R'")) == 22
    assert not db.rows("SELECT * FROM paper_sessions")


def test_schedule_boundaries_and_clock_rollback(client, monkeypatch):
    clock = 1780000000000
    monkeypatch.setattr(coach, "now", lambda: clock)
    miss = post(client, ROUTE, answer(client, correct=False))
    assert miss["due"] == clock + 600000
    clock -= 1
    assert client.post(ROUTE, json=answer(client)).status_code == 409
    clock = miss["due"] - 1
    early = post(client, ROUTE, answer(client))
    assert early["level"] == 0 and early["due"] == miss["due"]
    for level, days in enumerate([1, 3, 7, 14, 30, 30], 1):
        clock += 1
        assert client.get(COACH).json()["recommended"] == "context"
        result = post(client, ROUTE, answer(client))
        assert result["due"] == clock + days * 86400000 and result["level"] == min(
            level, 5
        )
        clock = result["due"] - 1


def test_concurrency_conflicts_and_invalid_input(client):
    payload = answer(client)
    for change in (
        {"reasoning": "          "},
        {"choice": "C"},
        {"revision": False},
        {"answer": "B"},
    ):
        assert client.post(ROUTE, json=payload | change).status_code == 422
    assert client.post(ROUTE, json=payload | {"prompt_id": "0" * 64}).status_code == 409
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda _: post(client, ROUTE, payload), range(2))
    assert a == b
    assert (
        client.post(ROUTE, json=payload | {"request_id": uuid4().hex}).status_code
        == 409
    )
    assert (
        client.post(ROUTE, json=payload | {"reasoning": "Changed my mind"}).status_code
        == 409
    )
    assert len(db.rows("SELECT * FROM journal_entries")) == 1


def test_journal_rollback_then_file_retry(client, monkeypatch):
    payload = answer(client)

    def fail():
        raise OSError("synthetic failure")

    original = domain.insert_journal

    def abort(*args):
        original(*args)
        fail()

    with monkeypatch.context() as m:
        m.setattr(domain, "insert_journal", abort)
        with pytest.raises(OSError):
            client.post(ROUTE, json=payload)
    assert not db.rows("SELECT * FROM journal_entries")
    assert not db.rows("SELECT * FROM coach_attempts")
    with monkeypatch.context() as m:
        m.setattr(domain, "journal_materialize", fail)
        result = client.post(ROUTE, json=payload)
        assert result.status_code == 503 and "feedback" not in result.text
    assert post(client, ROUTE, payload)["revision"] == 1
    assert len(db.rows("SELECT * FROM journal_entries")) == 1


def test_only_latest_deviation_can_link_to_practice(tape, client):
    key = finish(tape, client)
    payload = lesson(review(client, key))
    uid = post(client, LESSONS, payload)["journal_id"]
    assert client.get(COACH).json()["reviews"][0]["journal_id"] == uid
    receipt = post(client, ROUTE, answer(client) | {"review": uid})
    assert (
        uid
        in client.get("/api/journal/entries/" + receipt["journal_id"]).json()["content"]
    )
    post(client, LESSONS, payload | {"revision": 1, "verdict": "FOLLOWED_PLAN"})
    assert client.get(COACH).json()["reviews"] == []
    assert client.post(ROUTE, json=answer(client) | {"review": uid}).status_code == 409
    assert client.get(COACH + "/context/history").json()[0]["review"] == uid


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("STALE", "STALE_OR_FUTURE_EVIDENCE"),
        ("FUTURE", "STALE_OR_FUTURE_EVIDENCE"),
        ("WIDE", "SPREAD_LIMIT"),
        ("MOVED", "DEVIATION_LIMIT"),
        ("CLOSED", "MARKET_NOT_OPEN"),
        ("DISCONNECTED", "DISCONNECTED"),
        ("DISABLED", "EMERGENCY_DISABLED"),
        ("EXPOSURE", "EXPOSURE_LIMIT"),
        ("LOSS", "DAILY_LOSS_LIMIT"),
        ("BUSY", "ACTIVE_ORDER_LIMIT"),
        ("UNKNOWN", "ACCOUNT_MODE_UNVERIFIED"),
        ("CURRENCY", "ACCOUNT_CURRENCY_MISMATCH"),
    ],
)
def test_risk_blocks_have_zero_events(client, case, reason):
    r = post(client, BROKER, exercise(case))
    assert r["status"] == "BLOCKED" and reason in r["decision"]["reasons"]
    assert not r["events"] and not r["ack"] and not r["filled_units"]
    assert not r["capabilities"]["order_routing"] and not r["decision"]["order_routing"]


@pytest.mark.parametrize(
    ("scenario", "status", "filled"),
    [
        ("FILL", "FILLED", 3000),
        ("SPLIT", "FILLED", 3000),
        ("CANCEL", "CANCELED", 0),
        ("PARTIAL_CANCEL", "CANCELED", 1000),
        ("REJECT", "REJECTED", 0),
    ],
)
def test_replayed_lifecycle(client, scenario, status, filled):
    cfg = exercise(scenario, side="SELL", symbol="GBPUSD")
    data = post(client, BROKER, cfg)
    assert data["status"] == status
    assert data["filled_units"] == filled and data["unfilled_units"] == 3000 - filled
    assert data == client.get(BROKER + "/" + cfg["request_id"]).json()
    assert all(e["fill"]["price"] == "1.25000" for e in data["events"] if e["fill"])
    assert not db.rows("SELECT * FROM forward_runs") and not db.rows(
        "SELECT * FROM paper_sessions"
    )


def test_simulator_protocol_paging_and_identity():
    sim = simulate("synthetic", Scenario.SPLIT, "EURUSD", Side.BUY, 3000)
    assert not any(
        hasattr(sim, attr) for attr in ("submit", "cancel", "connect", "replace")
    )
    assert sim.events_after(0, limit=1) + sim.events_after(1, limit=2) == sim.events
    assert not sim.events_after(3, limit=1) and len({e.id for e in sim.events}) == 3
    assert not sim.instrument("AUDUSD")
    assert [e.fill.quantity for e in sim.events if e.fill] == [1000, 2000]
    assert sim.events[1].fill.price == sim.evidence.ask
    with pytest.raises(ValueError):
        sim.events_after(-1, limit=1)


def test_simulator_input_boundaries_and_race(client):
    for change in (
        {"units": 0},
        {"units": True},
        {"units": -1},
        {"units": 1.25},
        {"units": 1000},
        {"symbol": "OTHER"},
        {"scenario": "LIVE"},
        {"token": "forbidden"},
    ):
        assert client.post(BROKER, json=exercise() | change).status_code == 422
    for qty in (1001, 101000):
        assert (
            "INVALID_INSTRUMENT_OR_QUANTITY"
            in post(client, BROKER, exercise("FILL", units=qty))["decision"]["reasons"]
        )
    cfg = exercise()
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda _: post(client, BROKER, cfg), range(2))
    assert a == b and len(client.get(BROKER).json()["items"]) == 3
    assert client.post(BROKER, json=cfg | {"units": 4000}).status_code == 409
    with db.transaction() as conn:
        conn.execute("DROP TRIGGER protect_broker_exercises_update")
        conn.execute(
            "UPDATE broker_exercises SET digest='changed' WHERE id=?",
            (cfg["request_id"],),
        )
    assert client.get(BROKER + "/" + cfg["request_id"]).status_code == 409


def test_restart_preserves_progress_and_simulation(client):
    receipts = []
    for label in ("LOW", "MEDIUM", "HIGH"):
        receipt = post(client, ROUTE, answer(client) | {"confidence": label})
        assert receipt["confidence"] == label
        receipts.insert(0, receipt)
    result = post(client, BROKER, exercise())
    code = """
import json,sys
from pathlib import Path
sys.modules['MetaTrader5']=None
from research_backend.app import db,broker_exercises,coach
db.DATABASE=Path(sys.argv[1])
db.initialize()
print(json.dumps([broker_exercises.replay(sys.argv[2]),coach.history('context',100)]))
"""
    p = subprocess.run(
        [sys.executable, "-c", code, str(db.DATABASE), result["request"]["request_id"]],
        text=True,
        capture_output=True,
        check=True,
    )
    assert json.loads(p.stdout) == [result, receipts]
