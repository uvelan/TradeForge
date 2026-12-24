"""Full paper path using synthetic bid/ask data and deterministic local reviewer replies."""
import json
from types import SimpleNamespace

import pytest

from research_backend.app import agent_live_ai, config, paper_runtime
from scripts import ai_comparison as cmp, overnight, overnight_exports, overnight_runtime
from test_paper_runtime import isolated, prepare


def test_from_recorder_to_twelve_ledgers_report_and_exports(monkeypatch, tmp_path):
    sim = prepare(monkeypatch,cmp.LOCAL)
    base = tmp_path/"ai-data"/"fx-overnight"
    folder = base/str(overnight._today())
    folder.mkdir(parents=True)
    old = base.parent/"fx-comparison"/"book.json"
    old.parent.mkdir()
    old.write_text("isolated control")
    monkeypatch.setattr(cmp,"OVERNIGHT",base)
    monkeypatch.setattr(config,"MARKET_DIR",tmp_path)
    before = paper_runtime.snapshot("MONITORING")
    notes = []
    def poll(records):
        for record in records.values():
            for name in ("ml","gemma","bonsai"):
                record.setdefault(name,dict(verdict="PASS",reason="ALIGNED",finished_ms=record["at"]+10,latency_ms=10))
            record.setdefault("context",dict(changes=dict(move_15m=6,move_60m=10),finished_ms=record["at"]+10))

    worker = SimpleNamespace(poll=poll, shutdown=lambda:notes.append("shutdown"),
                             mt=SimpleNamespace(shutdown=lambda:notes.append("detach")))
    monkeypatch.setattr(cmp,"_reviewers",lambda *,overnight: ("mocked", worker))
    steps = []
    def next_bar(_):
        assert len(steps)<6, "worker did not drain"
        steps.append(agent_live_ai.comparison(sim.now,overnight=True))
        if len(steps)<4:
            sim.tick()
        else:
            sim.tick(dict.fromkeys(cmp.LOCAL,110346))
            (base/"stop").touch()

    monkeypatch.setattr(cmp, "time", SimpleNamespace(sleep=next_bar))
    cmp.watch(folder,overnight=True)
    assert all(len(s["rows"])==12 and s["order_authority"] is False for s in steps)
    assert notes == ["shutdown","detach"]
    assert old.read_text()=="isolated control"
    assert before["revision"] == paper_runtime.snapshot("MONITORING")["revision"]
    assert all(r["quantity"]==r["attempts"]==0 for r in paper_runtime.snapshot("MONITORING")["lanes"])
    session = overnight_runtime.reconcile(cmp._checkpoint(folder/"book.json"))
    assert session["status"] == "STOPPED" and not cmp._exposed(session)
    assert all(r["quant"]["reason"]=="UNAVAILABLE" for r in session["reviews"].values())
    brief = json.loads((folder/"morning.json").read_bytes())
    assert brief["reconciled"] and not brief["provisional"]
    assert brief["rows"][0]["closed"] == 4
    assert brief["rows"][8]["closed"] == 4
    assert brief["rows"][7]["closed"] == brief["rows"][11]["closed"] == 0
    assert brief["rows"][9]["closed"] == 2
    exported = overnight_exports.export(session,tmp_path/"offline")
    assert exported["counts"]["labeled_rows"] == 4 and not exported["engine_executed"]
    assert (folder/"morning.md").is_file()
    next(iter(session["reviews"].values()))["ml"]["reason"] = "ALTERED"
    with pytest.raises(ValueError, match="review archive"):
        overnight_runtime.reconcile(session)
    assert agent_live_ai.comparison(sim.now,overnight=True)["status"]=="STOPPED"
