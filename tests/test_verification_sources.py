"""Exercise source gates with tiny local inputs and no market dependency."""
from hashlib import sha256
import json
import sqlite3
import sys

import pytest

from scripts import verification_sources as sources
from scripts import verify_changes as runner


@pytest.fixture
def midnight(tmp_path, monkeypatch):
    directory = tmp_path / "quotes"
    directory.mkdir()
    payload = b"immutable input"
    part = directory / "AUDUSD.parquet"
    part.write_bytes(payload)
    manifest = json.dumps({"partitions": [{"file": part.name, "sha256": sha256(payload).hexdigest()}]})
    pin = tmp_path / "pin.json"
    pin.write_text(manifest)
    (directory / "manifest.json").write_text(manifest)
    monkeypatch.setattr(sources, "MIDNIGHT_PIN", pin)
    monkeypatch.setenv(sources.SOURCES["midnight"], str(directory))
    return directory


@pytest.mark.parametrize("change", ["removed", "renamed", "modified", "extra", "manifest"])
def test_staged_midnight_changes_block_dispatch(midnight, change, monkeypatch):
    receipt = sources.inspect_source("midnight")
    assert receipt["files"] == 2
    part = midnight / "AUDUSD.parquet"
    if change == "removed":
        midnight.rename(midnight.with_name("moved"))
    elif change == "renamed":
        part.rename(midnight / "other.parquet")
    elif change == "modified":
        part.write_bytes(b"changed")
    elif change == "extra":
        (midnight / "unknown.parquet").write_bytes(b"unknown")
    else:
        (midnight / "manifest.json").write_text("{}")
    monkeypatch.setattr(runner, "command", lambda *args: pytest.fail("dispatched with changed inputs"))
    row = runner.execute("midnight", midnight.parent, ("8001", "8002"), 1, receipt)
    assert row["status"] == "BLOCKED"
    assert "after preflight" in row["reason"] and "TRADEFORGE_MIDNIGHT_QUOTES" in row["reason"]


def test_fail_before_scheduling_any_job(tmp_path, monkeypatch):
    monkeypatch.delenv("TRADEFORGE_T10_SOURCE_STORAGE", raising=False)
    monkeypatch.setattr(runner, "clean_head", lambda: "a" * 40)
    monkeypatch.setattr(runner, "ROOT", tmp_path / "worktree")
    monkeypatch.setattr(runner, "allocate_ports", lambda _: pytest.fail("unexpected dispatch"))
    evidence = tmp_path / "evidence"
    monkeypatch.setattr(sys, "argv", ["verify_changes.py", "--full", "--out", str(evidence)])
    assert runner.main() == 2
    report = json.loads((evidence / "report.json").read_text())
    assert report["results"] == [] and report["status"] == "BLOCKED"
    assert "TRADEFORGE_T10_SOURCE_STORAGE" in report["reason"]


def test_only_the_consumer_receives_an_input(tmp_path, monkeypatch):
    for job, key in sources.SOURCES.items():
        folder = tmp_path / job
        folder.mkdir()
        monkeypatch.setenv(key, str(folder))
    for job in (*sources.SOURCES, "default"):
        scratch = tmp_path / ("scratch-" + job)
        scratch.mkdir()
        env = runner.environment(scratch, ("8100", "8200"), job)
        selected = set(sources.SOURCES.values()).intersection(env)
        assert selected == ({sources.SOURCES[job]} if job in sources.SOURCES else set())


@pytest.mark.parametrize("job", ["backend", "paired"])
def test_catalog_and_csv_are_pinned(job, tmp_path, monkeypatch):
    archive = tmp_path / "research"
    (archive / "market").mkdir(parents=True)
    (tmp_path / "tf-i08e-source").mkdir()
    series, csv = {}, {}
    db = sqlite3.connect(archive / "tradeforge.sqlite3")
    try:
        db.execute("CREATE TABLE datasets(id TEXT PRIMARY KEY, sha256 TEXT, relative_path TEXT)")
        for symbol in sources.t10.SYMBOLS:
            path = archive / "market" / (symbol + ".parquet")
            path.write_bytes(symbol.encode())
            checksum = sha256(path.read_bytes()).hexdigest()
            db.execute("INSERT INTO datasets VALUES (?, ?, ?)", (symbol, checksum, path.name))
            series[symbol] = {"symbol": symbol, "timeframe": "M5",
                              "partitions": [{"id": symbol, "sha256": checksum}]}
            ref = tmp_path / "tf-i08e-source" / f"{symbol}_{sources.t10.DAY}_M5_BID.csv"
            ref.write_bytes(b"csv")
            csv[symbol] = {"provider_m5_sha256": sha256(ref.read_bytes()).hexdigest()}
        db.commit()
    finally:
        db.close()
    for name, data in (("ARCHIVE_PIN", {"run": {"selection": {"series": series}}}), ("CSV_PIN", csv)):
        pin = tmp_path / name
        pin.write_text(json.dumps(data))
        monkeypatch.setattr(sources.t10, name, pin)
    root = tmp_path if job == "backend" else archive
    monkeypatch.setenv(sources.SOURCES[job], str(root))
    initial = sources.inspect_source(job)
    assert initial["files"] == (5 if job == "backend" else 3)
    (ref if job == "backend" else path).write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        sources.inspect_source(job, initial)
