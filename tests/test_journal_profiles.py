"""Only synthetic portable snapshots may be used here."""
import json
from pathlib import Path
import sys

import pytest

from research_backend.app import db
from scripts import forex_backup, journal_inventory
from scripts.journal_profiles import saved_versions
from tradeforge.database import open_database


@pytest.fixture
def offline(tmp_path, monkeypatch):
    source = tmp_path / "source"
    open_database(source).dispose()
    (source / "research").mkdir()
    monkeypatch.setattr(db, "DATABASE", source / forex_backup.DATABASES[1])
    db.initialize()
    with db.transaction() as conn:
        for rev in (1, 2):
            conn.execute("INSERT INTO strategy_versions VALUES (?,?,?,?,?,?,?)",
                         ("ST-" + "a" * 32, rev, "SV-" + str(rev) * 32, "now",
                          "ARCHIVED" if rev == 1 else "DRAFT", "b" * 64, '{"name":"private-name"}'))
        conn.execute("INSERT INTO cash_rule VALUES (?,?,?,?,?,?)",
                     ("c" * 64, "NSE", "private-cash-rule", 1, "{}", 1))
        for kind, key in (("RULE", "d"), ("NOTE", "e")):
            conn.execute("INSERT INTO daily_research VALUES (?,?,?,?,?,?,?,?,?)",
                         (key * 64, "BSE", "TEST", kind, "private-note", 1, "now", "{}", None))
    archive = forex_backup.create(source, tmp_path / "backups")
    return forex_backup.restore(archive, tmp_path / "restored"), archive / forex_backup.MANIFEST


def test_saved_id_projection_and_separate_comparison(offline):
    root, manifest = offline
    before = forex_backup.inspect(root)
    versions = saved_versions(root, manifest)
    assert forex_backup.inspect(root) == before
    assert {v["id"] for v in versions} == {
        "saved.strategy.SV-" + "1"*32, "saved.strategy.SV-" + "2"*32,
        "saved.cash." + "c"*64, "saved.daily." + "d"*64,
    }
    prior = {"profile": journal_inventory.profile_coverage(versions[:-1])}
    report = journal_inventory.profile_coverage(versions, prior)
    assert report["changes"] == dict(added=[versions[-1]["id"]], removed=[], changed=[])
    assert report["summary"]["change_counts"] == dict(added=1, removed=0, changed=0)
    assert "saved." not in json.dumps(report["summary"])
    assert "private-" not in json.dumps(report)
    assert str(root) not in json.dumps(report)
    assert all(row["status"] == "missing" for row in report["methods"])


def test_refuses_active_linked_and_unsealed_inputs(offline, monkeypatch):
    root, manifest = offline
    path = root / forex_backup.DATABASES[1]
    with monkeypatch.context() as scope:
        scope.setenv("TRADEFORGE_DATA_DIR", str(path.parent))
        with pytest.raises(ValueError, match="Active"):
            saved_versions(root, manifest)
    with pytest.raises(ValueError):
        saved_versions(manifest.parent, manifest)
    wal = Path(str(path) + "-wal")
    wal.touch()
    with pytest.raises(ValueError, match="closed"):
        saved_versions(root, manifest)
    wal.unlink()
    link = root.parent / "hard-link"
    link.hardlink_to(path)
    with pytest.raises(ValueError, match="Shared"):
        saved_versions(root, manifest)
    link.unlink()
    with path.open("ab") as stream:
        stream.write(b"tampered")
    with pytest.raises(ValueError, match="match"):
        saved_versions(root, manifest)
    path.write_bytes(b"TradeForge PostgreSQL 1\n")
    with pytest.raises(ValueError, match="sealed"):
        saved_versions(root, manifest)


def test_profile_command_does_not_expose_private_paths(offline, monkeypatch, capsys):
    root, manifest = offline
    monkeypatch.setattr(sys, "argv", ["journal_inventory", "--profile", str(root),
                                    "--manifest", str(manifest)])
    (root / ".terminal-control").mkdir()
    with pytest.raises(SystemExit):
        journal_inventory.main()
    captured = capsys.readouterr()
    assert not captured.out and "offline restore" in captured.err
    assert str(root) not in captured.err and str(manifest) not in captured.err


def test_cli_compare_exposes_saved_ids_only_in_private_json(offline, monkeypatch, capsys, tmp_path):
    root, manifest = offline
    previous = tmp_path / "previous.json"
    previous.write_text(json.dumps({"version": 1, "methods": [], "profile": {"version": 1, "methods": []}}))
    args = ["journal_inventory", "--profile", str(root), "--manifest", str(manifest),
            "--compare", str(previous)]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(journal_inventory, "frontend", lambda: [])
    monkeypatch.setitem(sys.modules, "MetaTrader5", None)
    monkeypatch.setenv("TRADEFORGE_STORAGE", str(tmp_path / "active"))
    monkeypatch.setenv("TRADEFORGE_DATA_DIR", str(tmp_path / "active/research"))
    journal_inventory.main()
    summary = capsys.readouterr().out
    assert "saved." not in summary and json.loads(summary)["profile"]["change_counts"]["added"] == 4
    args.append("--json")
    journal_inventory.main()
    report = json.loads(capsys.readouterr().out)
    assert report["summary"] == json.loads(summary)
    assert len(report["profile"]["changes"]["added"]) == 4
