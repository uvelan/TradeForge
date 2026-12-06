"""Operator occupancy is independent of research candidates and stable across retry/read order."""
import numpy as np

from research_backend.app.midnight_routes import replay_operator_choices


def test_tie_break_excludes_other_sessions_unsaved_pass_future_and_missing_legacy():
    plan = dict(entry=100, stop=110, target=80, risk=10, planned_R=2)
    def case(key, branch="short", at=10):
        return dict(id=key, branch=branch, decision=at, plan=plan, decision_quote={"ms":at*1000},
                    events=[dict(state="qualified",at=at)])
    def record(at=10, **fields):
        return dict(kind="paper",at=at,partition="P",plan=plan) | fields
    tape=np.array([[10100,89,91],[11000,100,102],[12000,99,101],[13000,80,82],[14000,78,80]])
    cfg={"target":"fixed_2R"}
    cases=[case("later"),case("a-long","long"),case("b-first"),case("a-pass"),case("a-unsaved"),case("future",at=20)]
    receipts={k:record() for k in ("b-first","later","a-long")}
    receipts.update({"future":record(20),"another-pair":record(),"a-pass":record(kind="pass",plan={})})
    def project(rows, db, cutoff):
        replay_operator_choices(rows,db,"P",tape,{},30,cutoff,cfg,None)
        return {c["id"]:c for c in rows}
    result=project(cases,receipts,15)
    assert [e["state"] for e in result["b-first"]["operator_events"]]==["order","filled","closed"]
    assert result["later"]["operator_events"][0]["reason"]=="PAIR_BUSY"
    assert result["a-long"]["operator_events"][0]["reason"]=="PAIR_BUSY"
    assert result["a-pass"]["operator_events"]==[]
    assert "operator" not in result["a-unsaved"] and "operator" not in result["future"]
    assert all(c["events"]==[dict(state="qualified",at=c["decision"])] for c in cases)
    # Old partial records have a journal identity but cannot justify a displayed execution.
    legacy=project([case("a"),case("b")],{"a":record(plan={}),"b":record()},15)
    assert "unavailable" in legacy["a"]["operator_error"]
    assert "unavailable" in legacy["b"]["operator_error"]
    assert legacy["a"]["operator_events"]==legacy["b"]["operator_events"]==[]
