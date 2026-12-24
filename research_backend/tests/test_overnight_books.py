"""Real session and ledger transitions against isolated, synthetic quotes."""
from datetime import UTC, datetime
from copy import deepcopy
import pytest

from test_paper_runtime import prepare, change, isolated
from scripts import ai_comparison as cmp, overnight_runtime as rt
from research_backend.app.paper_budget import Blocked


def setup_books(monkeypatch, tmp_path):
    sim = prepare(monkeypatch, cmp.LOCAL)
    folder = tmp_path / "fx-overnight" / str(datetime.fromtimestamp(sim.now/1000, UTC).date())
    session, config = cmp.start(sim.now, "demo-model", folder/"book.json", overnight=True)
    return sim, folder, session, config


def test_native_paper_replay_and_ledger_tamper(monkeypatch, tmp_path):
    sim, folder, session, cfg = setup_books(monkeypatch, tmp_path)
    assert session["version"] == 3 and list(session["books"]) == list("ABCDEFGHIJKL")
    cmp.tick(session, cfg)
    assert len(session["books"]["A"]["state"]["pending"]) == 4
    assert not session["books"]["H"]["state"]["pending"]
    assert not session["books"]["J"]["state"]["pending"]
    tampered = deepcopy(session)
    first, second, *_ = tampered["books"]["A"]["actions"]
    first["setup_id"] = second["setup_id"]
    with pytest.raises(ValueError, match="setup mismatch"):
        rt.reconcile(tampered)
    damaged = deepcopy(session)
    next(iter(damaged["books"]["A"]["slots"].values()))["reservation"] = None
    with pytest.raises(ValueError, match="RECONCILIATION_REQUIRED"):
        rt.reconcile(damaged)
    sim.tick()
    cmp.tick(session, cfg)
    assert len(session["books"]["J"]["state"]["pending"]) == 2
    assert len(session["books"]["A"]["state"]["positions"]) == 4
    sim.tick(dict.fromkeys(cmp.LOCAL,110346))
    cmp.tick(session, cfg, stop=True)
    assert session["status"] == "STOPPED"
    assert rt.reconcile(session)["reconciled"]
    cmp.save(folder/"book.json",session)
    brief = rt.publish(folder)
    assert len(brief["rows"]) == 12 and not brief["provisional"]
    assert brief["rows"][0]["net_cents"] == 1164
    assert "Baseline opportunities" in (folder/"morning.md").read_text(encoding="utf8")
    assert rt.freeze(folder.parent,sim.now+86400000)["model"]["count"] == 4
    session["books"]["A"]["state"]["cash"] += 1
    with pytest.raises(ValueError, match="Ledger"):
        rt.reconcile(session)


@pytest.mark.parametrize("field", ["spread", "low", "high", "quote_ms"])
def test_checkpoint_rejects_changed_training_inputs(monkeypatch, tmp_path, field):
    sim, folder, session, cfg = setup_books(monkeypatch, tmp_path)
    cmp.tick(session, cfg)
    next(iter(session["reviews"].values()))["facts"][field] += 60000
    with pytest.raises(ValueError, match="setup mismatch"):
        rt.reconcile(session)


@pytest.mark.parametrize("reserved", [False, True])
def test_revalidate_cached_consensus_before_resuming(monkeypatch, tmp_path, reserved):
    sim, folder, session, cfg = setup_books(monkeypatch, tmp_path)
    cmp.tick(session, cfg)
    for r in session["reviews"].values():
        for name in ("ml", "gemma", "bonsai"):
            r[name] = dict(verdict="PASS", reason="ALIGNED", finished_ms=r["at"], latency_ms=0)
    sim.tick()
    cmp.tick(session, cfg)
    if reserved:
        sim.tick()
        cmp.tick(session, cfg)
    assert bool(session["books"]["I"]["actions"]) == reserved
    rt.reconcile(session)
    record = next(iter(session["reviews"].values()))
    assert record["I"]["verdict"] == "PASS"
    # Remove the other books' dependency on Gemma to isolate I's replay.
    for arm in "CDE":
        session["books"][arm] = deepcopy(session["books"]["H"])
        session["books"][arm]["state"]["account"]["portfolio"] = "fx_comparison_" + arm
    rt.reconcile(session)
    del record["gemma"]
    with pytest.raises(ValueError, match="approval mismatch"):
        rt.reconcile(session)
    path = folder/"book.json"
    cmp.save(path, session)
    restored, _ = cmp.start(sim.now, session["run"], path, overnight=True)
    assert restored["status"] == "DRAINING" and restored["research_invalid"]


def test_restart_boundaries_and_control_gap(monkeypatch, tmp_path):
    sim, folder, session, cfg = setup_books(monkeypatch, tmp_path)
    path = folder/"book.json"
    cmp.tick(session, cfg)
    cmp.save(path,session)
    with pytest.raises(Blocked,match="WRONG_COMPARISON_PROFILE"):
        cmp.start(sim.now,session["run"],path)
    original = deepcopy(session["research"])
    change("PAUSE")
    change("RESUME")
    loaded, cfg = cmp.start(sim.now,session["run"],path,overnight=True)
    assert loaded["research"] == original and loaded["status"] == "DRAINING"
    cmp.tick(loaded,cfg)
    assert loaded["status"] == "STOPPED" and not cmp._exposed(loaded)
    loaded["research"]["weights"]["ml"] = .9
    with pytest.raises(ValueError,match="pin"):
        rt.reconcile(loaded)
