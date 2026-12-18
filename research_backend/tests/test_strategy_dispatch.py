"""Synthetic observations only. The fixture fences providers and checks for capture/order writes."""
from threading import Event

import pytest

from test_paper_runtime import isolated, prepare, change
from research_backend.app import db, paper_runtime as runtime, paper_desk as desk
from research_backend.app import strategy_dispatch as dispatch
from research_backend.app.evaluation_pool import Pool
from research_backend.app.markets.contracts import digest


@pytest.fixture
def pool():
    pool = Pool()
    yield pool
    pool.close()


def lanes():
    return runtime.snapshot("TEST")["lanes"]


def cuts(s):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        views,_ = runtime._candidates(conn,desk.settings(conn),s.owners)
    return {k:dispatch.freeze(v) for k,v in views.items()}


def test_four_workers_receipts_are_replayable(monkeypatch,pool):
    s = prepare(monkeypatch,("AUDUSD","NZDUSD","NSE","BSE"))
    runtime.tick(s.owners,pool)
    rows = lanes()
    assert sum(r["status"]=="RESERVED" for r in rows)==3
    assert len({r["evaluation"]["receipt"] for r in rows})==1
    for row in rows:
        result = row["evaluation"]
        pin = result.pop("lane_receipt")
        assert digest([row["identity"],result])==pin
        assert result["features"]==4 and result["calculations"]==8
        assert result["winner"]==("FX_GAP_V1" if row["venue"]=="FX" else "CASH_TREND_V1")


def test_shared_variants_and_known_at_peer(monkeypatch,pool):
    s = prepare(monkeypatch,("AUDUSD","NZDUSD"))
    data = cuts(s)
    a,b = sorted(data)
    calls = []
    original = dispatch.paper_baselines.signal
    def count(item,assessment):
        calls.append(item["identity"])
        return original(item,assessment)
    monkeypatch.setattr(dispatch.paper_baselines,"signal",count)
    rules = {a:[dispatch.Rule("PRIMARY"),dispatch.Rule("COPY"),dispatch.Rule("PEER",peer=b),
                dispatch.Rule("TIGHT",max_spread=0),dispatch.Rule("OFF",enabled=False)],
             b:[dispatch.Rule("SECONDARY")]}
    result = dispatch.evaluate(pool,data,rules)
    assert sorted(calls)==[a,b]
    assert result["features"]==2 and result["calculations"]==6
    assert {m["disposition"] for m in result["decisions"][a]["members"]} >= {
        "ALIAS","WINNER","NO_SIGNAL","EXCLUDED"}
    class Reverse:
        def evaluate(self,tasks,timeout_ms):
            rows = pool.evaluate(reversed(tasks),timeout_ms)
            return dict(reversed(list(rows.items())))
    assert dispatch.evaluate(Reverse(),data,rules)==result
    data[b]["assessment"]["at_ms"]+=1
    mismatch = dispatch.evaluate(pool,data,rules)
    assert mismatch["decisions"][a]["reason"]=="PEER_MISALIGNED"
    assert a not in mismatch["order"]


@pytest.mark.parametrize("scenario,reason",[
    ("pause","PAUSED"),("changed","EVALUATION_CHANGED"),("shutdown","STOPPING"),
    ("missing","INVALID_RESULT"),("timeout","TIMEOUT"),("error","EVALUATOR_UNAVAILABLE"),
    ("inconsistent","INVALID_RESULT"),("forged","INVALID_RESULT"),("both","EVALUATOR_UNAVAILABLE")])
def test_late_bad_or_cancelled_comparison(monkeypatch,pool,scenario,reason):
    s = prepare(monkeypatch)
    stop = Event()
    class Interference:
        def evaluate(self,tasks,timeout_ms):
            rows = pool.evaluate(tasks,0 if scenario=="timeout" else timeout_ms)
            if scenario=="pause":
                change("PAUSE")
            if scenario=="changed":
                s.tick()
            if scenario=="shutdown":
                stop.set()
            if scenario=="error":
                raise RuntimeError("PRIVATE")
            if scenario=="missing":
                return {}
            if scenario=="inconsistent":
                rows[tasks[0].key]["value"]["status"]="NO_SIGNAL"
            if scenario=="forged":
                rows[tasks[1].key]["value"]["side"]="SELL"
            if scenario=="both":
                for task in tasks:
                    rows[task.key]["value"]["side"]="SELL"
            return rows
    runtime.tick(s.owners,Interference(),stop.is_set)
    lane, = lanes()
    assert lane["reason"]==reason
    assert lane["status"]=="BLOCKED" and lane["attempts"]==lane["quantity"]==0
    if scenario=="timeout":
        runtime.tick(s.owners,pool)
        assert lanes()[0]["status"]=="WAIT_BAR"


def test_missing_owner_cannot_switch_to_legacy(monkeypatch):
    prepare(monkeypatch)
    runtime.tick(None)
    lane, = lanes()
    assert lane["reason"]=="WAITING_FOR_OWNER" and lane["attempts"]==0


def test_protection_committed_before_slow_new_comparison(monkeypatch,pool):
    s = prepare(monkeypatch,("AUDUSD","NSE"))
    fx = next(group["stream_id"] for group in s.groups if group["venue"]=="FX")
    owners = {fx:s.owners[fx]}
    runtime.tick(owners,pool)
    s.tick()
    runtime.tick(owners,pool)
    assert next(r for r in lanes() if r["venue"]=="FX")["quantity"]==1000
    s.tick({"AUDUSD":110346,"NSE":10200})
    observed = []
    class Stalled:
        def evaluate(self,tasks,timeout_ms):
            observed.extend(lanes())
            return pool.evaluate(tasks,0)
    runtime.tick(s.owners,Stalled())
    closed = next(r for r in observed if r["venue"]=="FX")
    assert closed["wins"]==1 and closed["net"]==291 and closed["quantity"]==0
    assert next(r for r in lanes() if r["venue"]=="NSE")["reason"]=="TIMEOUT"


@pytest.mark.parametrize("field",["side","order","definition","authority","reason","receipt"])
def test_malformed_batch_has_no_authority(monkeypatch,pool,field):
    s = prepare(monkeypatch,("NSE",))
    original = dispatch.configured
    def corrupt(pool,views):
        batch = original(pool,views)
        decision = batch["decisions"][s.ids["NSE"]]
        if field=="side":
            decision["side"]=decision["members"][0]["side"]="SELL"
        elif field=="order":
            batch["order"]=[]
        elif field=="definition":
            decision["members"][0]["definition"]="a"*64
        elif field=="authority":
            batch["order_authority"]=True
        elif field=="reason":
            decision["reason"]="NO_SIGNAL"
        batch.pop("receipt")
        batch["receipt"]=digest(batch) if field!="receipt" else "0"*64
        return batch
    monkeypatch.setattr(dispatch,"configured",corrupt)
    runtime.tick(s.owners,pool)
    lane, = lanes()
    assert lane["reason"]=="EVALUATOR_UNAVAILABLE" and lane["attempts"]==0
    assert lane["evaluation"] is None
