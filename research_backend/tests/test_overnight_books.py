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


def test_v3_cold_start_reporting_and_read_only_marks(monkeypatch, tmp_path):
    from scripts import overnight
    from research_backend.app.agent_live_ai import project_comparison
    sim, folder, session, cfg = setup_books(monkeypatch, tmp_path)
    cmp.tick(session, cfg)
    sim.tick()
    views = cmp.tick(session, cfg)
    snapshot = deepcopy(session)
    summary = cmp.report(session, views=views)
    panel = project_comparison(summary, sim.now, overnight=True)
    quant = panel["reviewers"]["quant"]
    assert quant["errors"] == 0 and quant["waiting_history"] == quant["count"] == 4
    assert session == snapshot
    cmp.save(folder/"book.json", session)
    before = (folder/"book.json").read_bytes()
    report = overnight.pnl(folder)
    assert report["order_authority"] is False and len(report["rows"]) == 12
    a = report["rows"][0]
    assert a["open"] == 4 and a["realized_cents"] == 0
    for row, diag in zip(panel["rows"], report["rows"], strict=True):
        assert row["arm"] == diag["arm"]
        assert row["floating_cents"] == diag["floating_cents"]
        assert row["net_cents"] == diag["realized_cents"]
        assert "positions" not in row
    mark_ms = panel["rows"][0]["mark_ms"]
    for delta in (10_000, 10_001):
        display = project_comparison(summary, mark_ms+delta, overnight=True)
        assert display["rows"][0]["floating_cents"] == (a["floating_cents"] if delta == 10_000 else None)
    partial = dict(views)
    partial.pop(next(iter(partial)))
    assert cmp.report(session, views=partial)["rows"][0]["floating_cents"] is None
    assert project_comparison(cmp.report(session), sim.now, overnight=True)["rows"][0]["floating_cents"] is None
    assert a["floating_cents"] == a["total_cents"] and a["floating_cents"] < 0
    assert report["rows"][7]["total_cents"] == 0
    assert (folder/"book.json").read_bytes() == before
    monkeypatch.setattr(overnight.providers, "now", lambda: snapshot["updated_ms"] + 30_001)
    stale = overnight.pnl(folder)
    assert stale["status"] == "STALE" and stale["rows"][0]["total_cents"] is None


def test_status_expires_cached_open_marks_without_erasing_realized(monkeypatch, tmp_path, capsys):
    import json
    import sys
    from scripts import overnight
    from research_backend.app.agent_live_ai import project_comparison

    sim, folder, session, cfg = setup_books(monkeypatch, tmp_path)
    cmp.tick(session, cfg)
    sim.tick()
    views = cmp.tick(session, cfg)
    summary = cmp.report(session, views=views)
    summary["rows"][0]["net_cents"] = 125
    panel = project_comparison(summary, sim.now, overnight=True)
    assert panel["rows"][0]["floating_cents"] is not None
    cmp.save(folder.parent/"status.json", summary)
    cmp.save(folder.parent/"panel.json", panel)
    monkeypatch.setattr(cmp, "OVERNIGHT", folder.parent)
    monkeypatch.setattr(sys, "argv", ["overnight", "status"])
    stamp = panel["rows"][0]["mark_ms"]
    monkeypatch.setattr(overnight.providers, "now", lambda: stamp+10_001)
    capsys.readouterr()
    overnight.main()
    row = json.loads(capsys.readouterr().out)["rows"][0]
    assert row["floating_cents"] is None and row["net_cents"] == 125


@pytest.mark.parametrize("side,expected", [(1, 6), (-1, -17)])
def test_v3_bid_ask_marks_and_freshness(side, expected):
    from types import SimpleNamespace
    from scripts.overnight_pnl import marked_row
    item = dict(currency="USD", scale=100000, identity="pair", symbol="AUDUSD")
    pos = dict(item=item, lots=[[65000, 1000]], quantity=1000, net=-4, registry_id="pin",
               unpriced=False, side=side, opened_ms=500, quote={"observed_ms": 900})
    state = dict(positions={"key": pos}, episodes=[dict(native_net=70)], pending={}, unsettled=[])
    book = dict(state=state, actions=[])
    quote = SimpleNamespace(observed_ms=1000, bid=65010, ask=65013)
    views = {"pair": dict(registry_id="pin", quote=quote)}
    row = marked_row("A", book, views, 11000)
    assert row["floating_cents"] == expected and row["total_cents"] == 70+expected
    for now in (999, 11001):
        assert marked_row("A", book, views, now)["total_cents"] is None
    views["pair"]["registry_id"] = "other"
    assert marked_row("A", book, views, 1000)["total_cents"] is None
    assert marked_row("A", book, {}, 1000)["realized_cents"] == 70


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
