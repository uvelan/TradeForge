import json
from pathlib import Path

import pytest

from scripts import baseline_files as files, baseline_report as report


def seed(tmp_path):
    source, dest = tmp_path / "source", tmp_path / "sealed"
    for name in ("research/crt-ny-forward/run/registration.json",
                 "runtime/midnight-monitor-reviewed-20261217/paper/STOP.json",
                 "midnight-history/quotes.parquet", "midnight-calendar-v2/day.ics"):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    (source / "midnight-history/.publication.lock").write_bytes(b"")
    (source / "unrelated.json").write_bytes(b"private")
    return source, dest


def test_supplemental_copy(tmp_path):
    source, dest = seed(tmp_path)
    captured = files.capture(source, dest)
    assert captured == files.verify(dest)
    assert captured["files"] == 4
    assert "midnight-weekly" in captured["absent_or_empty"]
    assert not (dest / "files/unrelated.json").exists()
    with pytest.raises(ValueError):
        files.capture(source, dest)
    with pytest.raises(ValueError):
        files.capture(source, source / "inside")
    (dest / "files/midnight-history/quotes.parquet").write_bytes(b"changed")
    with pytest.raises(ValueError, match="mismatch"):
        files.verify(dest)


def test_changed_source_does_not_publish(tmp_path, monkeypatch):
    source, dest = seed(tmp_path)
    copy = files.shutil.copyfile

    def mutate(src, dst):
        copy(src, dst)
        src.write_bytes(b"changed")

    monkeypatch.setattr(files.shutil, "copyfile", mutate)
    with pytest.raises(ValueError, match="Source changed"):
        files.capture(source, dest)
    assert not dest.exists()


def test_reject_extra_files_and_untrusted_manifest(tmp_path):
    source, dest = seed(tmp_path)
    files.capture(source, dest)
    (dest / "files/extra.txt").write_text("extra")
    with pytest.raises(ValueError):
        files.verify(dest)
    (dest / "receipt.json").write_text(json.dumps({"files": {"../../other": [1, "abc"]}}))
    with pytest.raises(ValueError):
        files.verify(dest)


def test_no_live_postgres_target(monkeypatch):
    monkeypatch.setattr(report.postgres, "open_pg", lambda *a, **kw: pytest.fail("Unexpected connection"))
    for db in ("tradeforge", "restore_", "restore_01234567890g", "restore_012345678900/"):
        with pytest.raises(ValueError, match="disposable"):
            report.compare_postgres(db, {})


def test_readiness_has_no_secret_values_or_file_names(monkeypatch, tmp_path):
    monkeypatch.setenv("TRADEFORGE_KITE_API_KEY", "secret-test-key")
    monkeypatch.setattr(report, "_tasks", lambda: ["Ready"])
    monkeypatch.setenv("TRADEFORGE_DATA_DIR", str(tmp_path / "alt"))
    monkeypatch.setattr(report.postgres, "active", lambda path, schema: path.parent == tmp_path / "alt")
    def command(*args, **kwargs):
        if "--show-toplevel" in args:
            return str(tmp_path).encode()
        if "status" in args:
            return b"private-file"
        return b"1"
    monkeypatch.setattr(report, "_command", command)
    data = report.readiness(Path(tmp_path))
    assert data["postgres_binding"]["research"] and not data["standard_layout"]
    assert data["dirty"] and data["environment_presence"]["KITE_API_KEY"]
    assert "secret-test-key" not in json.dumps(data)
    assert "private-file" not in json.dumps(data)
