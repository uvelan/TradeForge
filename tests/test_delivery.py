"""Offline delivery-state tests. No access to the operator ledger or application database."""
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from threading import Thread

import pytest

from scripts import delivery


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(delivery, "revision", lambda: {"branch": "main", "sha": "0" * 40})
    (tmp_path / delivery.INPUTS[0]).write_text(
        "ID,Work item,Depends on,Acceptance evidence,Status\n"
        "P0-01,First,,Receipt,Planned\nJ-01,Journal,P0-01,Journal,Planned\n"
        "P10-01,Pilot,,Approval,Gated\n", encoding="utf-8")
    for name in delivery.INPUTS[1:]:
        (tmp_path / name).write_text("Plan", encoding="utf-8")
    store = delivery.Ledger(tmp_path / "test.sqlite3", tmp_path)
    store.write()
    return store


ACTIVE = dict(owner="lead", branch="codex/test", next="private-command", worktree="private-path")


def test_resume_and_evidence(ledger):
    ledger.write()
    assert ledger.read()["revision"] == 1
    assert delivery.snapshot(ledger)["tasks"]["P0-01"]["status"] == "ready"
    with pytest.raises(ValueError, match="Dependencies"):
        ledger.write("J-01", 1, "active", ACTIVE)
    with pytest.raises(ValueError, match="gated"):
        ledger.write("P10-01", 1, "active", ACTIVE)
    ledger.write("P0-01", 1, "active", ACTIVE)
    with pytest.raises(ValueError, match="Missing"):
        ledger.write("P0-01", 2, "implemented", {})
    ledger.write("P0-01", 2, "implemented", dict(head="a" * 40, tests="receipt"))
    with pytest.raises(ValueError, match="changed head"):
        ledger.write("P0-01", 3, "review", dict(head="b" * 40))
    ledger.write("P0-01", 3, "review", {})
    with pytest.raises(ValueError, match="Missing"):
        ledger.write("P0-01", 4, "merged", {})
    ledger.write("P0-01", 4, "merged", dict(review="reviewed", pr="1", merge="b" * 40))
    with pytest.raises(ValueError, match="Missing"):
        ledger.write("P0-01", 5, "verified", {})
    ledger.write("P0-01", 5, "verified", dict(ci="run", evidence="proof"))
    reopened = delivery.Ledger(ledger.db, ledger.docs)
    reopened.write()
    snap = delivery.snapshot(reopened)
    assert snap["revision"] == len(snap["history"]) == 6
    assert snap["tasks"]["J-01"]["status"] == "ready"
    assert "private-" not in json.dumps(snap)
    assert reopened.read()["tasks"]["P0-01"]["worktree"] == "private-path"


def test_evidence_belongs_to_the_recorded_revision(ledger):
    ledger.write("P0-01", 1, "active", ACTIVE)
    ledger.write("P0-01", 2, "implemented", dict(head="a" * 40, tests="receipt"))
    with pytest.raises(ValueError, match="changed head"):
        ledger.write("P0-01", 3, "implemented", dict(head="b" * 40))
    ledger.write("P0-01", 3, "review", {})
    with pytest.raises(ValueError, match="verified"):
        ledger.write("P0-01", 4, "review", dict(ci="old", evidence="old"))
    ledger.write("P0-01", 4, "merged", dict(review="approved", pr="12", merge="c" * 40))
    with pytest.raises(ValueError, match="changed merge"):
        ledger.write("P0-01", 5, "merged", dict(merge="d" * 40))
    ledger.write("P0-01", 5, "active", {})
    task = ledger.read()["tasks"]["P0-01"]
    assert not {"pr", "review", "head", "merge", "tests"} & task.keys()


def test_concurrent_writers_and_rollback(ledger):
    def checkpoint(_):
        try:
            ledger.write("P0-01", 1, "active", ACTIVE)
            return "saved"
        except ValueError as exc:
            assert "Stale checkpoint" in str(exc)
            return "stale"
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(checkpoint, range(2))) == ["saved", "stale"]
    writer = sqlite3.connect(ledger.db)
    try:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("DELETE FROM checkpoints")
        assert ledger.read()["revision"] == 2
    finally:
        writer.close()
    assert ledger.read()["revision"] == 2


def test_source_drift_and_bad_graph(ledger):
    path = ledger.docs / delivery.INPUTS[0]
    path.write_text(path.read_text().replace("First,,", "First,J-01,"), encoding="utf-8")
    with pytest.raises(ValueError, match="cyclic"):
        delivery.catalog(path)
    assert delivery.snapshot(ledger)["drift"]
    with pytest.raises(ValueError, match="Reconcile"):
        ledger.write("P0-01", 1, "active", ACTIVE)


def test_serve_allowlist_and_host(ledger):
    with delivery.ThreadingHTTPServer(("127.0.0.1", 0), delivery.handler(ledger)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for url, code, headers in [("/status.json", 200, {}), ("/", 200, {}),
                                       ("/../.git/config", 404, {}), ("/test.sqlite3", 404, {}),
                                       ("/status.json", 403, {"Host": "example.com"})]:
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                conn.request("GET", url, headers=headers)
                response = conn.getresponse()
                assert response.status == code
                if url == "/status.json" and code == 200:
                    assert json.load(response)["revision"] == 1
                conn.close()
        finally:
            server.shutdown()
            thread.join()
