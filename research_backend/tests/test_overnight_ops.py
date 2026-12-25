import pytest

from scripts import overnight as ops, ai_comparison as cmp, overnight_supervisor as supervisor
from test_paper_runtime import prepare, change, isolated
from test_overnight_books import setup_books
from research_backend.app import db
from research_backend.app.markets import instrument_registry as registry, stream_plan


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


def test_superseded_source_blocks_transactional_renewal(monkeypatch, tmp_path):
    sim = prepare(monkeypatch, cmp.LOCAL)
    monkeypatch.setattr(cmp, "OVERNIGHT", tmp_path)
    monkeypatch.setattr(ops, "_demo", lambda: True)
    source = registry.latest(str(ops._today()))
    declarations = [{k: row[k] for k in registry.Declaration.model_fields}
                    for row in source["instruments"]]
    declarations[0]["provider_symbol"] = declarations[0]["symbol"] + ".new"
    sim.now += 86400000
    day, snap = str(ops._today()), ops.inspect_desk()
    register = registry._register

    def replace_before_write(req, guard):
        register(registry.Registration(day=source["day"], instruments=declarations,
                                       expected_id=source["id"]))
        return register(req, guard)

    monkeypatch.setattr(registry, "_register", replace_before_write)
    with pytest.raises(ValueError, match="unchanged"):
        ops.renew(snap, day)
    assert not ops.inspect_desk()["eligible"]
    with db.transaction() as conn:
        assert registry.current_id(conn, day) is None


def test_renewal_crossing_cutoff_is_blocked(monkeypatch, tmp_path):
    sim = prepare(monkeypatch, cmp.LOCAL)
    monkeypatch.setattr(cmp, "OVERNIGHT", tmp_path)
    monkeypatch.setattr(ops, "_demo", lambda: True)
    sim.now += 86400000
    day, snap = str(ops._today()), ops.inspect_desk()
    register = registry._register

    def delay_write(req, guard):
        sim.now = sim.now - sim.now % 86400000 + (20 * 60 + 40) * 60000
        return register(req, guard)

    monkeypatch.setattr(registry, "_register", delay_write)
    with pytest.raises(ValueError, match="unchanged"):
        ops.renew(snap, day)
    assert not ops.renew(snap, day)
    with db.transaction() as conn:
        assert registry.current_id(conn, day) is None


def test_disabled_plan_protects_orphan_without_reviewers(monkeypatch, tmp_path):
    sim, folder, session, cfg = setup_books(monkeypatch, tmp_path)
    monkeypatch.setattr(cmp, "OVERNIGHT", folder.parent)
    cmp.tick(session, cfg)
    assert cmp._exposed(session)
    cmp.save(folder/"book.json", session)
    stream_plan.change(stream_plan.Change(action="STOP", revision=cfg.revision))
    monkeypatch.setattr(ops, "_demo", lambda: pytest.fail("demo probe"))
    monkeypatch.setattr(cmp, "_reviewers", lambda **kw: pytest.fail("reviewer load"))

    def spawn():
        assert (folder/"stop").is_file()
        cmp.watch(folder, overnight=True)

    assert supervisor.run(folder.parent, ops.inspect_desk, lambda *_: pytest.fail("renewal"),
                          spawn, None, allow_renewal=True, once=True,
                          clock=lambda: sim.now) == "orphan_protect"
    recovered = cmp._checkpoint(folder/"book.json")
    assert recovered["status"] == "STOPPED" and not cmp._exposed(recovered)
    with pytest.raises(ValueError, match="Active FX"):
        ops.inspect_desk()
    (folder.parent / "stop").touch()
    assert supervisor.run(folder.parent, ops.inspect_desk, None, None, None,
                          continuous=True, once=True, clock=lambda: sim.now) == "manual_stop"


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
