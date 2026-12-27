import pytest
import json
from types import SimpleNamespace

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


def test_supervised_book_cannot_drop_ownership_by_restarting_standalone(monkeypatch, tmp_path):
    _, folder, session, _ = setup_books(monkeypatch, tmp_path)
    lock = SimpleNamespace(in_transaction=True)
    owner = cmp._Admission(folder, lock, "first")
    owner.commit(session, protecting=True)
    # The supervisor may have removed an outdated grant after a write failure.
    assert not owner.gate.exists()
    standalone = cmp._Admission(folder, lock, None)
    standalone.commit(cmp._checkpoint(owner.path), protecting=True)
    assert not standalone()


@pytest.mark.parametrize("fault", ["blocked", "expired", "stale", "wrong_writer", "wrong_session", "missing",
                                   "revoked_during_lookup", "denied"])
def test_pending_entry_requires_current_ownership_even_after_restart(monkeypatch, tmp_path, fault):
    from scripts import overnight_runtime

    sim, folder, _, _ = setup_books(monkeypatch, tmp_path)
    folder.mkdir(parents=True)
    base = folder.parent
    path = folder / "book.json"
    gate = base / "admission.json"
    monkeypatch.setattr(cmp, "OVERNIGHT", base)
    workers = SimpleNamespace(poll=lambda records: None, shutdown=lambda: None)
    monkeypatch.setattr(cmp, "_reviewers", lambda **kw: ("demo-model", workers))
    original = cmp.save
    steps = []
    revoked = []
    authority = cmp.ledger._authority

    def lookup(conn, state, request, at):
        evidence = authority(conn, state, request, at)
        if fault == "revoked_during_lookup" and getattr(request, "action", None) == "ENTRY" and not revoked:
            original(gate, dict(json.loads(gate.read_bytes()), blocked=True))
            revoked.append(at)
        return evidence

    monkeypatch.setattr(cmp.ledger, "_authority", lookup)

    def write(target, data):
        if fault == "denied" and target == path and len(steps) == 2:
            assert data["books"]["A"]["state"]["positions"]
            raise PermissionError("checkpoint denied")
        original(target, data)

    def advance(_):
        book = cmp._checkpoint(path)
        steps.append(book)
        if len(steps) == 3:
            raise InterruptedError("verified recovery")
        token = "first"
        sim.tick()
        grant = dict(writer=token, day=folder.name, revision=book["control_revision"],
                     checked_ms=sim.now, session=supervisor.session_key(book), blocked=False)
        if len(steps) == 2:
            assert len(book["books"]["A"]["state"]["pending"]) == 4
            if fault == "blocked":
                grant["blocked"] = True
            elif fault == "stale":
                sim.now += 30_001
                grant["checked_ms"] = sim.now
            elif fault == "expired":
                grant["checked_ms"] -= 30_001
            elif fault == "wrong_writer":
                grant["writer"] = "other"
            elif fault == "wrong_session":
                grant["session"][1] = "other"
            elif fault == "missing":
                gate.unlink()
                return
        original(base/"supervisor.json", {"phase":"running", "blocked":False})
        original(gate, grant)

    monkeypatch.setattr(cmp, "time", SimpleNamespace(sleep=advance))
    monkeypatch.setattr(cmp, "save", write)
    if fault == "denied":
        with pytest.raises(PermissionError, match="checkpoint denied"):
            cmp.watch(folder, overnight=True, writer_token="first")
        assert cmp._checkpoint(path) == steps[-1]
        assert json.loads((base/"status.json").read_bytes())["updated_ms"] == steps[-1]["updated_ms"]
        monkeypatch.setattr(cmp, "save", original)
    with pytest.raises(InterruptedError, match="verified recovery"):
        cmp.watch(folder, overnight=True, writer_token="restart" if fault == "denied" else "first")
    saved = overnight_runtime.reconcile(cmp._checkpoint(path))
    if fault == "revoked_during_lookup":
        assert revoked == [sim.now]
    assert saved["status"] == "PAUSED" and saved["protected_ms"] == sim.now
    assert not cmp._exposed(saved)
    assert all(row["fills"] == 0 for row in cmp.report(saved)["rows"])
