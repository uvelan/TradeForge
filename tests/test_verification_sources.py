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


@pytest.mark.parametrize("job",["backend","paired","midnight"])
def test_private_phase_evidence_rejects_wrong_names_and_skips(tmp_path,job):
    from scripts import private_markets as private
    from xml.etree import ElementTree as ET
    for phase,names in private.PHASES[job].items():
        suite=ET.Element("testsuite")
        for name in names:
            ET.SubElement(suite,"testcase",name=name)
        target=tmp_path/(phase+".xml")
        ET.ElementTree(suite).write(target)
    assert sum(private.verify_results(job,tmp_path).values())=={"backend":2,"paired":2,"midnight":7}[job]
    case=suite[0]
    case.set("name","different test")
    ET.ElementTree(suite).write(target)
    with pytest.raises(ValueError):
        private.verify_results(job,tmp_path)
    case.set("name",names[0])
    ET.SubElement(case,"skipped")
    ET.ElementTree(suite).write(target)
    with pytest.raises(ValueError):
        private.verify_results(job,tmp_path)


def test_private_runner_does_not_abandon_remaining_jobs(tmp_path,monkeypatch):
    from scripts import private_markets as private
    for name in runner.SOURCES.values():
        monkeypatch.delenv(name,raising=False)
    source=tmp_path/"approved"
    source.mkdir()
    monkeypatch.setenv(runner.SOURCES["paired"],str(source))
    monkeypatch.setattr(runner,"ROOT",tmp_path/"code")
    monkeypatch.setattr(runner,"clean_head",lambda:"a"*40)
    monkeypatch.setattr(runner,"dependencies",lambda jobs:None)
    monkeypatch.setattr(runner,"LOCKS",())
    monkeypatch.setattr(runner,"preflight",lambda jobs,out:{"paired":{"files":3}})
    monkeypatch.setattr(runner,"inspect_source",lambda job,receipt:receipt)
    inventories=iter(["before","changed"])
    monkeypatch.setattr(sources,"snapshot_inventory",lambda job:next(inventories))
    monkeypatch.setattr(private,"verify_results",lambda job,folder:{"capture":1,"reopen":1})
    def execute(job,*args,**kwargs):
        assert job=="paired" and kwargs["private_only"]
        return dict(status="PASS",job=job)
    monkeypatch.setattr(runner,"execute",execute)
    out=tmp_path/"evidence"
    assert private.main(out,"a"*40)==1
    report=json.loads((out/"report.json").read_bytes())
    assert [r["status"] for r in report["results"]]==["BLOCKED","FAIL","BLOCKED"]
    assert "inventory changed" in report["results"][1]["integrity_error"]


def test_private_runner_rejects_overlapping_inputs(tmp_path,monkeypatch):
    from scripts import private_markets as private
    nested=tmp_path/"research"
    nested.mkdir()
    monkeypatch.setenv(runner.SOURCES["backend"],str(tmp_path))
    monkeypatch.setenv(runner.SOURCES["paired"],str(nested))
    monkeypatch.delenv(runner.SOURCES["midnight"],raising=False)
    assert set(private.independent_roots(tmp_path.parent/"results"))==set(runner.SOURCES)
    with pytest.raises(ValueError,match="evidence"):
        private.independent_roots(nested/"out")


def test_private_inventory_includes_unpinned_additions(tmp_path,monkeypatch):
    import stat
    monkeypatch.setenv(runner.SOURCES["paired"],str(tmp_path))
    file=tmp_path/"archive"
    file.write_bytes(b"case")
    file.chmod(stat.S_IREAD)
    try:
        initial=sources.snapshot_inventory("paired")
        assert initial["files"]==1
    finally:
        file.chmod(stat.S_IWRITE|stat.S_IREAD)
    file.unlink()
    assert sources.snapshot_inventory("paired")!=initial
