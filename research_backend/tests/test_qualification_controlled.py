"""Cross-check the rehearsal's independent projection against real disposable paper streams."""
from copy import deepcopy
import json

import pytest

from research_backend.app import db,event_store,paper_ledger,paper_desk,paper_runtime
from scripts.qualification_worker import SYMBOLS,_books,_check_profile,_fault
from scripts.qualification_ledger import audit
from scripts.qualification_run import stats,targets
from test_paper_runtime import isolated,prepare,refresh


def test_reconcile_exposure_recovery_and_immutable_cash(monkeypatch):
    s = prepare(monkeypatch,SYMBOLS)
    event_store.save_preferences(event_store.Preferences(revision=0,desktop=True,stages=["PAPER_CLOSED"]))
    refresh(s)
    before = _books()
    assert [b["pending"] for b in before]==[2,1]
    for kind,expected in (("duplicate","OWNER_REJECTED"),("clock","CLOCK_REJECTED"),
                          ("disk","SQLITE_FULL_ROLLED_BACK")):
        assert _fault(s,kind)==expected
        assert _books()==before
    s.tick()
    refresh(s)
    assert [b["open"] for b in _books()]==[2,1]
    paper_runtime.tick({})
    assert [b["unpriced"] for b in _books()]==[2,1]
    s.prices = dict(EURUSD=110500,GBPUSD=110500,NSE=10600,BSE=10600)
    s.tick()
    refresh(s)
    books = _books()
    assert [b["net_minor"] for b in books]==[890,377]
    assert all(not (b["open"] or b["unpriced"] or b["pending"]) for b in books)
    assert _fault(s,"lease")=="ACK_LOSS_FENCED" and _books()==books
    for name in (paper_desk.FX,paper_desk.CASH):
        projection = paper_ledger.audit(name)
        with db.transaction() as conn:
            rows = conn.execute("SELECT id,kind,payload FROM desk_report WHERE kind=? ORDER BY rowid",
                                (paper_ledger.KIND+name,)).fetchall()
        for field in ("cash","capital_held","risk_held","revision"):
            damaged = deepcopy(projection)
            damaged[field]+=1
            with pytest.raises(ValueError):
                audit(rows,damaged)
        pin,kind,raw = rows[-1]
        payload = json.loads(raw)
        payload["data"]["fee"]+=1
        for damaged in (rows[:-1],rows+[rows[-1]],rows[:-1]+[(pin,kind,json.dumps(payload))]):
            with pytest.raises(ValueError):
                audit(damaged,projection)


def test_only_disposable_storage_can_start(monkeypatch,tmp_path):
    monkeypatch.setenv("TRADEFORGE_STORAGE",str(tmp_path/"offline"))
    with pytest.raises(ValueError):
        _check_profile()


def test_low_space_and_per_worker_telemetry(monkeypatch,tmp_path):
    from types import SimpleNamespace
    from scripts import qualification_run as runner
    report = dict(resources={},residency=[],observations=0,restores=2,failures=[])
    runner.sample(report,dict(worker_kib=90))
    assert report["residency"]==[]
    report["observations"] = 4
    for size in (100,120,108):
        runner.sample(report,dict(worker_kib=size))
    report["restores"]+=1
    runner.sample(report,dict(worker_kib=88))
    assert [r["change_kib"] for r in report["residency"]]==[8,0]
    assert report["resources"]["worker_kib"]==120
    monkeypatch.setattr(runner.shutil,"disk_usage",lambda p:SimpleNamespace(free=(512 if p==tmp_path else 4096)<<20))
    with pytest.raises(RuntimeError,match="disk floor"):
        runner.capacity(report,tmp_path.parent,tmp_path)
    assert report["min_free_mib"]==512 and report["failures"]==["LOW_DISK"]


def test_target_boundaries_and_absent_measurements():
    assert stats([*range(100,0,-1)])==dict(n=100,p50=50,p95=95,p99=99)
    assert targets(dict(visible_change=stats([3000]),reserve_decision=stats([1999]),
                        commit_to_shadow=stats([2000])))==dict(visible_change="FAIL",visible_quote="UNMEASURED",
                                                               reserve_decision="PASS",commit_to_shadow="FAIL")
