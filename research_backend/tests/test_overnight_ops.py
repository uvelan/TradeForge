from datetime import timedelta

import pytest

from scripts import overnight as ops, ai_comparison as cmp, overnight_supervisor as supervisor
from test_paper_runtime import prepare, change, isolated
from test_overnight_books import setup_books
from research_backend.app import db
from research_backend.app.markets import instrument_registry as registry


def test_registry_renewal_serializes_and_rechecks(monkeypatch,tmp_path):
    sim = prepare(monkeypatch, cmp.LOCAL)
    monkeypatch.setattr(cmp,"OVERNIGHT",tmp_path/"fx-overnight")
    monkeypatch.setattr(ops,"_demo",lambda: True)
    snapshot = ops.inspect_desk()
    assert snapshot["registered"] and snapshot["ready"] and snapshot["eligible"]
    sim.now += 86400000
    tomorrow = str(ops._today())
    snap = ops.inspect_desk()
    assert snap["eligible"] and not snap["registered"]
    with pytest.raises(ValueError, match="unchanged"):
        ops.renew(dict(snap,plan="replacement"),tomorrow)
    with db.transaction() as conn:
        assert registry.current_id(conn,tomorrow) is None
    assert ops.renew(snap,tomorrow)
    assert ops.inspect_desk()["registered"]
    with pytest.raises(ValueError,match="unchanged"):
        ops.renew(snap,tomorrow)
    sim.now += 2*86400000
    assert not ops.renew(snap,str(ops._today()))


def test_recheck_pause_and_stop_before_renewal(monkeypatch,tmp_path):
    sim = prepare(monkeypatch,cmp.LOCAL)
    monkeypatch.setattr(cmp,"OVERNIGHT",tmp_path)
    monkeypatch.setattr(ops,"_demo",lambda: True)
    sim.now += 86400000
    day = str(ops._today())
    snap = ops.inspect_desk()
    (tmp_path/"stop").touch()
    with pytest.raises(ValueError):
        ops.renew(snap,day)
    change("PAUSE")
    assert not ops.inspect_desk()["demo"]
    with db.transaction() as conn:
        assert registry.current_id(conn,day) is None


@pytest.mark.parametrize("damage", [False, True])
def test_root_stop_before_reviewer_load(monkeypatch,tmp_path,damage):
    sim, folder, session, cfg = setup_books(monkeypatch,tmp_path)
    monkeypatch.setattr(cmp,"OVERNIGHT",folder.parent)
    cmp.tick(session,cfg)
    if damage:
        session["research"]["weights"]["ml"] = .8
    cmp.save(folder/"book.json",session)
    (folder.parent/"stop").touch()
    monkeypatch.setattr(cmp,"_reviewers",lambda **kw:pytest.fail("reviewer load during drain"))
    cmp.watch(folder,overnight=True)
    recovered = cmp._checkpoint(folder/"book.json")
    assert recovered["status"] == "STOPPED" and not cmp._exposed(recovered)
    assert (folder.parent/"stop").exists()


def test_invalid_or_duplicate_mapping_is_not_eligible():
    rows = [dict(provider="MT5",venue="FX",symbol=s,identity=s,mapping_version="v",scale=5)
            for s in cmp.LOCAL]
    group = dict(provider="MT5",venue="FX",members=rows)
    assert ops._matches(rows,group)
    assert not ops._matches(rows[:-1],group)
    assert not ops._matches(rows[:-1]+[rows[0]],group)
    assert not ops._matches([dict(r,mapping_version="x") for r in rows],group)
