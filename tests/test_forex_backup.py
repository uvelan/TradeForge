import pytest

from research_backend.app import db
from scripts import forex_backup as backup
from tradeforge.database import open_database


@pytest.mark.parametrize("body", ["{}", "[]", '{"files":[]}', '{"files":{}}'])
def test_bad_manifest_fails_cleanly(tmp_path, body):
    (tmp_path / backup.MANIFEST).write_text(body, encoding="utf-8")
    with pytest.raises(ValueError):
        backup.verify(tmp_path)


def profile(tmp_path, monkeypatch):
    source = tmp_path / "source"
    open_database(source).dispose()
    market = source / "research"
    market.mkdir()
    monkeypatch.setattr(db, "DATABASE", market / "tradeforge.sqlite3")
    db.initialize()
    archive = market / "tick-archives" / "one.jsonl"
    archive.parent.mkdir()
    archive.write_text("sealed")
    return source


def test_backup_and_restore_preserve_archives(tmp_path, monkeypatch):
    source = profile(tmp_path, monkeypatch)
    snap = backup.create(source, tmp_path / "backups")
    assert len(backup.verify(snap)["files"]) == 3
    restored = backup.restore(snap, tmp_path / "restored")
    assert (restored / "research/tick-archives/one.jsonl").read_text() == "sealed"
    with pytest.raises(ValueError):
        backup.restore(snap, source)
    with pytest.raises(ValueError):
        backup.create(source, source / "recursive")
    (snap / "research/tick-archives/one.jsonl").write_text("changed")
    with pytest.raises(ValueError, match="inventory mismatch"):
        backup.restore(snap, tmp_path / "bad")
    assert not (tmp_path / "bad").exists()


def test_low_space_never_publishes(tmp_path, monkeypatch):
    from types import SimpleNamespace

    source = profile(tmp_path, monkeypatch)
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    target = tmp_path / "backups"
    with pytest.raises(ValueError, match="free space"):
        backup.create(source, target)
    assert list(target.iterdir()) == []


def test_disposable_terminal_recovery(tmp_path, monkeypatch, capsys):
    from scripts import terminal

    source = profile(tmp_path, monkeypatch)
    snap = backup.create(source, tmp_path / "backups")
    terminal.recovery_check(snap)
    assert "restored 3 files" in capsys.readouterr().out
    (snap / "research/tick-archives/one.jsonl").write_text("broken")
    with pytest.raises(ValueError, match="inventory mismatch"):
        terminal.recovery_check(snap)
    assert (source / "research/tick-archives/one.jsonl").read_text() == "sealed"
