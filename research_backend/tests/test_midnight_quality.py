from copy import deepcopy
from datetime import timedelta
import sqlite3

import numpy as np
import pytest

from research_backend.app import db
from research_backend.app.midnight_quality import Quality, snapshot, label, windows
from research_backend.app.midnight_quality_history import model_before
from research_backend.app.midnight_market import stamp
from research_backend.tests.test_midnight_adaptive import example, DAY, DECISION, CFG
from scripts.midnight_quality_import import insert
from scripts.midnight_learning import canonical


def ticks():
    return np.array([[DECISION*1000+i*1000,20020,20023] for i in range(-61,32)])


def test_no_future_tick_and_exact_staleness():
    q=ticks()
    f=snapshot(q,DECISION,CFG)
    assert f["ticks"]==61 and f["age_ms"]==0 and f["spread"]==3
    assert label(q,DECISION,CFG)=="clean"
    assert label(q[:-2],DECISION,CFG) is None
    q[62:,2]+=18
    assert snapshot(q,DECISION,CFG)==f
    assert label(q,DECISION,CFG)=="wide"
    assert label(np.delete(ticks(),range(62,66),axis=0),DECISION,CFG)=="clean"
    assert label(np.delete(ticks(),range(62,67),axis=0),DECISION,CFG)=="stale"
    assert list(windows(ticks(),DAY,CFG))==[(DECISION,4,61,0,3,"clean")]


def test_quality_is_veto_only():
    q=ticks()
    c=example()
    model=Quality()
    model.observe(4,"stale",99)
    keep,=model.apply([deepcopy(c)],q,CFG)
    assert keep["quality"]["clean_probability"] is None
    assert not keep["quality"]["veto"] and keep["quality"]["fill_probability"] is None
    model.observe(4,"stale")
    result,=model.apply([deepcopy(c)],q,CFG)
    assert result["events"][-1]["reason"]=="LOW_QUOTE_CONTINUITY"
    assert result["plan"]==c["plan"]
    blocked=example(calendar=None)
    assert model.apply([deepcopy(blocked)],q,CFG)==[blocked]
    with pytest.raises(ValueError):
        model.apply([c],q[:20],CFG)


def test_execution_database_and_cutoff(client):
    run="d"*64
    prior=str(DAY-timedelta(days=1))
    feature=canonical({"coords":[1,0,1,0]})
    control=canonical({"state":"closed","net_r":2})
    rows=[(run,symbol,d,t,0,60,0,3,"clean") for symbol,d,t in [
        ("AUDUSD",prior,DECISION-86400),("AUDUSD",str(DAY),DECISION),
        ("GBPUSD",prior,DECISION-86400)]]
    choices=[(run,"f"*20,"AUDUSD",prior,DECISION-86400,"retest","short",
              feature,control,control,1,DECISION-86390)]
    with db.transaction() as conn:
        conn.execute("INSERT INTO midnight_learning_runs VALUES (?,?,?,?,?,?)",
                     (run,"adaptive","exness:standard","{}","hash",db.utc_now()))
        assert insert(conn,(run,{},rows,choices))==(3,1)
        assert insert(conn,(run,{},rows,choices))==(0,0)
        past=model_before(conn,run,"AUDUSD",DAY,"2026-06-12")
        assert past.buckets[0]["clean"]==1 and len(past.attempts)==1
        excluded=model_before(conn,run,"AUDUSD",DAY,prior)
        assert not excluded.buckets and not excluded.attempts
    with pytest.raises(sqlite3.IntegrityError),db.transaction() as conn:
        conn.execute("DELETE FROM midnight_quality_windows")
    data=client.get("/api/midnight/learning?workflow=execution&symbol=AUDUSD&state=closed").json()
    assert data["summary"]["windows"]==2 and data["summary"]["net_r"]==2
    assert "&policy=execution&" in data["rows"][0]["replay"]
    path="/api/midnight/AUDUSD/2024-01-09/adaptive?policy=execution"
    assert client.post(path,json={"kind":"paper","at":DECISION,"case":"a"*20}).status_code==422
