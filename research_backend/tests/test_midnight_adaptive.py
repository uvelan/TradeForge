"""Causal adaptive policy, paper safety and learning database isolation."""
from copy import deepcopy
from datetime import timedelta
import sqlite3

from fastapi import HTTPException
import pytest

from research_backend.app import db
from research_backend.app.midnight_adaptive import consolidate
from research_backend.app.midnight_learning import prior_summary
from research_backend.app.midnight_routes import Action, freeze
from research_backend.app.strategy_midnight import rules_for
from research_backend.tests.test_midnight_reference import DAY, DECISION, run
from scripts.midnight_learning import insert, observation

CFG = rules_for("adaptive")["variants"]["adaptive"]


def example(**kwargs):
    case, = run(variant="adaptive", **kwargs)[0]
    return case


def test_decision_and_plan():
    assert not run(DECISION-1, variant="adaptive")[0]
    assert not run(remove=DECISION-60, variant="adaptive")[0]
    c = example()
    assert c["variant"] == "adaptive"
    assert c["events"][-1]["state"] == "qualified"
    assert c["plan"] == run()[0][0]["plan"]
    assert c["plan"]["size"]["risk_usd"] <= 50
    assert c["plan"]["planned_R"] == 2
    for override in [dict(risk_pct=0.51), dict(levels=(20030,20031,20000))]:
        with pytest.raises(HTTPException):
            freeze(c, Action(case=c["id"], at=DECISION, kind="paper", **override), CFG)


@pytest.mark.parametrize("changes,reason", [
    ({"evening":False},"NO_TARGET"),
    ({"calendar":None},"UNKNOWN_CALENDAR"),
    ({"late_spread":19},"STALE_OR_WIDE_QUOTE"),
    ({"volume":60},"VOLUME_NOT_ABOVE_SLOT_MEDIAN"),
    ({"breach":True},"ARM_EXTREME_BREACHED"),
])
def test_veto_cannot_be_bypassed(changes, reason):
    c = example(**changes)
    assert c["events"][-1]["reason"] == reason
    for group in [[example(),c],[c,example()]]:
        result, = consolidate(deepcopy(group), "test")
        assert len(result["paths"]) == 2
        assert result["events"][-1]["state"] == "rejected"
        assert result["events"][-1]["reason"] == reason
        with pytest.raises(HTTPException):
            freeze(result, Action(case=result["id"], at=DECISION, kind="paper"), CFG)


def test_overlap_and_disagreement():
    a,b = example(),example()
    b["pattern"] = "context_first"
    single, = consolidate(deepcopy([a,b]), "test")
    assert single["events"][-1]["state"] == "qualified"
    b["plan"]["stop"] += 1
    conflict, = consolidate([a,b], "test")
    assert conflict["events"][-1]["reason"] == "CONFLICTING_PLANS"
    assert not any(e["state"]=="qualified" for e in conflict["events"])


def test_learning_isolation_and_immutability(client):
    feed = "exness:standard"
    c = example(calendar=None)
    pin = dict(workflow="adaptive",id="a"*64,window=dict(start=str(DAY),end=str(DAY)))
    receipt = dict(pin=pin,outputs={"candidates.jsonl":{"sha256":"b"*64}})
    session = f"AUDUSD/{DAY}/adaptive"
    c.update(feed=feed,partition="hash",session=session,first_blocker="UNKNOWN_CALENDAR",
             replay=f"/?midnight={session}&case={c['id']}&at={DECISION}&run={pin['id']}")
    row = observation(c,pin,feed,"hash",CFG)
    assert "events" not in row[0][-1] and "net_R" not in row[0][-1]
    with db.transaction() as conn:
        assert insert(conn,receipt,feed,[row]) == 1
        assert insert(conn,receipt,feed,[row]) == 0
        assert prior_summary(conn,pin["id"],DAY,c)["observations"] == 0
        later = DAY+timedelta(days=1)
        assert prior_summary(conn,"other",later,c)["observations"] == 0
        assert prior_summary(conn,pin["id"],later,c)["observations"] == 1
        assert prior_summary(conn,pin["id"],later,dict(c,branch="long"))["observations"] == 0
    for table in ("midnight_learning_runs","midnight_observations","midnight_outcomes"):
        with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
            conn.execute("DELETE FROM "+table)
    path = "/api/midnight/learning"
    assert client.get(path).json()["summary"]["observations"] == 0
    response = client.get(path+"?workflow=adaptive&state=rejected&feed="+feed).json()
    assert response["rows"][0]["replay"] == c["replay"]
    assert response["summary"]["net_r"] is None
    assert client.get(path+"?limit=101").status_code == 422
    c["swing"]["known"] = DECISION+1
    with pytest.raises(ValueError, match="Future"):
        observation(c,pin,feed,"hash",CFG)
