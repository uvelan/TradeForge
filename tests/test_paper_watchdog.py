"""Deterministic lock and stale-authority regression tests on disposable SQLite files."""
import sqlite3
from contextlib import closing

import pytest

from scripts.paper_watchdog import Watchdog, admission_lock, approved, current


def checkpoint():
    return dict(seq=4, epoch="worker-a", worker_pid=104, at=100_000)


def poll(guard, snapshot, reports, *, owner=True, resources=True):
    return guard.poll(snapshot, reports.append, owner=lambda state: owner, resources=lambda: resources)


@pytest.mark.parametrize("age,admit,diagnose", [
    (-1, False, False), (0, True, True), (44_999, True, True), (45_000, True, True),
    (45_001, False, True), (45_999, False, True), (46_000, False, False),
])
def test_freshness_is_not_authority(age, admit, diagnose):
    state = checkpoint()
    t = state["at"] + age
    report = dict(state, health="OK")
    assert current(state, "worker-a", t, diagnostic=True) is diagnose
    assert approved(report, state, t) is admit
    for patch in (dict(epoch="foreign"), dict(seq=0), dict(worker_pid=3), dict(health="READ_FAULT")):
        assert not approved(dict(report, **patch), state, t)


def test_exclusive_lock_does_not_terminate_supervision(tmp_path):
    path = tmp_path / "synthetic.sqlite"
    clock = [100_000]
    waits, reports = [], []
    guard = Watchdog("worker-a", 5, lambda: clock[0], wait=waits.append)
    with closing(sqlite3.connect(path)) as writer, closing(sqlite3.connect(path, timeout=0)) as reader:
        writer.execute("CREATE TABLE heartbeat(seq INTEGER)")
        writer.execute("INSERT INTO heartbeat VALUES(4)")
        writer.commit()

        def snapshot():
            return dict(checkpoint(), seq=reader.execute("SELECT seq FROM heartbeat").fetchone()[0])

        assert poll(guard, snapshot, reports)["health"] == "OK"
        writer.execute("BEGIN EXCLUSIVE")
        # Original failure: a bare read throws before it can publish anything.
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            snapshot()
        for _ in range(10):
            held = poll(guard, snapshot, reports)
            assert held["health"] == "READ_FAULT" and held["at"] == 100_000
            assert not approved(held, checkpoint(), clock[0])
        assert len(waits) == 30 and sum(waits) < 2.5
        clock[0] += 45_001
        waits.clear()
        assert poll(guard, snapshot, reports)["health"] == "READ_FAULT"
        assert not waits
        writer.rollback()
        assert poll(guard, snapshot, reports)["health"] == "STALE"
        resumed = dict(snapshot(), at=clock[0], seq=5)
        assert approved(poll(guard, lambda: resumed, reports), resumed, clock[0])


def test_retry_never_extends_old_authority(tmp_path):
    path = tmp_path / "locked.sqlite"
    reports = []
    with closing(sqlite3.connect(path)) as writer, closing(sqlite3.connect(path, timeout=0)) as reader:
        writer.execute("CREATE TABLE t(x INTEGER)")
        writer.execute("BEGIN EXCLUSIVE")

        def read():
            reader.execute("SELECT * FROM t").fetchall()
            return checkpoint()

        guard = Watchdog("worker-a", 5, lambda: 100_000, wait=lambda delay: writer.rollback())
        assert poll(guard, read, reports)["health"] == "OK"
        assert [r["health"] for r in reports] == ["READ_FAULT", "OK"]
        assert reports[0]["at"] is None


def test_owner_loss_divergence_and_disk_pressure():
    reports = []
    guard = Watchdog("worker-a", 5, lambda: 100_000)
    assert poll(guard, checkpoint, reports)["health"] == "OK"
    assert poll(guard, checkpoint, reports, owner=False)["health"] == "OWNER_MISMATCH"
    assert poll(guard, checkpoint, reports, resources=False)["health"] == "RESOURCE_FAULT"
    assert poll(guard, lambda: dict(checkpoint(), seq=3), reports)["health"] == "DIVERGENCE"
    assert poll(guard, lambda: None, reports)["health"] == "READ_FAULT"
    assert poll(guard, lambda: dict(checkpoint(), epoch="x"), reports)["health"] == "OWNER_MISMATCH"
    assert all(not approved(r, checkpoint(), 100_000) for r in reports[1:])


def test_native_transaction_excludes_candidate_in_both_directions(tmp_path):
    db = tmp_path / "writer.sqlite3"
    with admission_lock(tmp_path) as granted:
        assert not granted and not db.exists()
    with closing(sqlite3.connect(db, timeout=0)) as native:
        native.execute("BEGIN IMMEDIATE")
        with admission_lock(tmp_path) as granted:
            assert not granted
        native.rollback()
        with admission_lock(tmp_path) as granted:
            assert granted
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                native.execute("BEGIN IMMEDIATE")
        native.execute("BEGIN IMMEDIATE")
