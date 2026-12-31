"""Synthetic profiles only. No account bindings, network access or operational files."""
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from copy import deepcopy

import pytest

from scripts import paper_controller as c
from scripts import paper_engine as engine
from scripts.paper_watchdog import Watchdog


@pytest.fixture
def profile(tmp_path, monkeypatch):
    path = tmp_path / "paper"
    clock = [1_800_000_000_000]
    monkeypatch.setattr(c, "now", lambda: clock[0])
    monkeypatch.setattr(c, "attest", lambda rev: None)
    pin = c.init(path, "synthetic-test-revision")
    return path, pin, clock


def acknowledge(path, pin):
    state = c.latest(path, pin)
    guard = Watchdog(state["epoch"], os.getpid(), c.now)
    return guard.poll(
        lambda: state, lambda h: c.write_json(path, "health", h),
        owner=lambda s: c.occupied(path, "worker"), resources=lambda: True,
    )


def next_tick(profile, *, epoch="a"):
    path, pin, clock = profile
    clock[0] += 1_000
    acknowledge(path, pin)
    return c.tick(path, pin, epoch)


@pytest.fixture
def owned(profile):
    path, pin, clock = profile
    with c.exclusive(path, "supervisor"), c.exclusive(path, "worker"):
        clock[0] += 5
        c.claim(path, pin, "a")
        yield profile


def test_cutoffs_ownership_and_halt(owned):
    path, pin, clock = owned
    assert c.latest(path, pin)["seq"] == 1
    with pytest.raises(c.Busy):
        with c.exclusive(path, "worker"):
            pytest.fail("Duplicate writer")
    with pytest.raises(ValueError, match="already"):
        c.start(path, pin)
    s1 = next_tick(owned)
    assert not engine.flat(s1["books"])
    s2 = next_tick(owned)
    assert all(row["admitted"] for row in s2["venues"].values())
    acknowledge(path, pin)
    healthy = c.status(path, pin)
    assert healthy["healthy"] and healthy["heartbeat_current"]
    assert healthy["paper_only"] and not healthy["order_authority"] and not healthy["enabled"]
    assert healthy["source"] == "SYNTHETIC"
    c.stop(path, pin)
    assert not c.status(path, pin)["healthy"]
    # A HALT cannot discard open trades. Protection remains active through settlement.
    s3 = next_tick(owned)
    assert s3["phase"] == "STOPPED" and engine.flat(s3["books"])
    for venue, book in s3["books"].items():
        (trade,) = book["trades"]
        assert (trade["realized"], trade["fees"]) == engine.ledger.net(venue, trade["buy"], trade["sell"])
    assert next_tick(owned) == s3
    assert c.pulses(path, pin, s1["at"], s3["at"]) == [s1, s2]
    assert c.pulses(path, pin, s2["at"], s3["at"], include_previous=True) == [s1, s2]
    assert c.pulses(path, pin, s3["at"]+1, clock[0]+100, include_previous=True) == [s3]
    assert c.pulses(path, pin, s1["origin"]+1, s1["at"], include_previous=True)[0]["seq"] == 0
    with pytest.raises(ValueError):
        c.claim(path, pin, "new")
    assert c.halted(path)


def test_no_fill_without_shared_lease(owned):
    path, pin, _ = owned
    next_tick(owned)
    with closing(sqlite3.connect(path / "writer.sqlite3")) as native:
        native.execute("BEGIN IMMEDIATE")
        s = next_tick(owned)
        assert s["phase"] == "PROTECT_ONLY" and engine.flat(s["books"])
        assert all(not b["trades"] and b["blocked"] == 1 for b in s["books"].values())


def test_missing_price_on_halt_remains_protected(owned, monkeypatch):
    path, pin, _ = owned
    next_tick(owned)
    next_tick(owned)
    c.stop(path, pin)

    def unavailable(venue, stamp):
        session, cohort, row = engine._fixture(venue, stamp)
        return session, cohort, dict(row, bid_size=0)

    original = engine.advance
    with monkeypatch.context() as patch:
        patch.setattr(engine, "advance", lambda books, permit: original(
            books, permit=permit, fixture=unavailable,
        ))
        paused = next_tick(owned)
    assert paused["phase"] == "PROTECT_ONLY" and not engine.flat(paused["books"])
    assert next_tick(owned)["phase"] == "STOPPED"


@pytest.mark.parametrize("fault", ["clock", "disk", "invalid", "stale", "owner"])
def test_lost_authority_rechecks_at_commit(owned, monkeypatch, fault):
    path, pin, clock = owned
    next_tick(owned)
    acknowledge(path, pin)
    clock[0] += 200
    if fault == "clock":
        clock[0] -= 300
        with pytest.raises(ValueError, match="clock"):
            c.tick(path, pin, "a")
        return
    if fault == "disk":
        monkeypatch.setattr(c, "resources", lambda profile: False)
    elif fault == "invalid":
        c.write_json(path, "health", {})
    elif fault == "stale":
        real = engine.advance

        def delayed(books, permit):
            clock[0] += 46_000
            return real(books, permit=permit)
        monkeypatch.setattr(engine, "advance", delayed)
    else:
        monkeypatch.setattr(c, "occupied", lambda *args: False)
    result = c.tick(path, pin, "a")
    assert result["phase"] == "PROTECT_ONLY"
    assert all(not b["trades"] for b in result["books"].values())


@pytest.mark.parametrize("fault", ["manifest", "established", "identity", "ahead", "missing", "payload", "gap"])
def test_corrupt_state_never_means_flat(owned, fault):
    path, pin, clock = owned
    next_tick(owned)
    if fault in ("manifest", "established"):
        c.write_json(path, fault, {"bogus": True})
    elif fault == "ahead":
        c.write_json(path, "witness", dict(seq=100, at=clock[0], sha="bogus"))
    elif fault == "missing":
        (path / ".runtime" / "witness").unlink()
    else:
        with closing(c.connect(path, write=True)) as db, db:
            db.execute({"identity": "UPDATE identity SET pin='foreign'",
                        "payload": "UPDATE pulses SET sha='bogus'",
                        "gap": "DELETE FROM pulses WHERE seq=1"}[fault])
    clock[0] += 1
    with pytest.raises((ValueError, OSError)):
        c.claim(path, pin, "replacement")
    with pytest.raises(ValueError):
        engine.flat({})
    with pytest.raises(ValueError):
        engine.flat(None)


@pytest.mark.parametrize("phase", ["pending", "filled"])
def test_recovery_between_commit_and_witness(owned, phase, monkeypatch):
    path, pin, clock = owned
    if phase == "filled":
        next_tick(owned)
    original = c.write_json

    def crash(folder, name, data):
        if name == "witness":
            raise OSError("post-commit crash")
        original(folder, name, data)

    with monkeypatch.context() as patch:
        patch.setattr(c, "write_json", crash)
        with pytest.raises(OSError, match="post-commit"):
            next_tick(owned)
    with pytest.raises(ValueError, match="witness"):
        c.latest(path, pin)
    clock[0] += 100
    c.claim(path, pin, "replacement")
    restored = c.latest(path, pin)
    assert restored["epoch"] == "replacement"
    for book in restored["books"].values():
        assert not engine.ledger.pending_signals(book)
        if phase == "pending":
            assert not book["trades"]
            assert next(iter(book["decisions"].values()))["reason"] == "RESTART"
        else:
            assert len(book["trades"]) == 1 and engine.ledger.reserved(book) > 0
    with pytest.raises(ValueError, match="Stale"):
        c.tick(path, pin, "a")
    final = next_tick(owned, epoch="replacement")
    assert engine.flat(final["books"])
    assert all(len(b["trades"]) == int(phase == "filled") for b in final["books"].values())


def test_rollback_before_commit_leaves_original_checkpoint(owned, monkeypatch):
    path, pin, _ = owned
    prior = deepcopy(c.latest(path, pin))

    def fail(db, path, state):
        db.execute("DELETE FROM pulses")
        raise OSError("write failure")
    monkeypatch.setattr(c, "_commit", fail)
    with pytest.raises(OSError, match="write failure"):
        next_tick(owned)
    assert c.latest(path, pin) == prior


def test_normal_and_optimized_launch_rejected(tmp_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.chdir(tmp_path)
        with pytest.raises(ValueError):
            c.attest("wrong")
    with monkeypatch.context() as patch:
        patch.setattr(c.subprocess, "check_output", lambda args, **kw:
                      b"dirty" if args[1] == "status" else b"valid")
        with pytest.raises(ValueError):
            c.attest("valid")
        with pytest.raises(ValueError):
            c.attest("wrong")
    result = subprocess.run(
        [sys.executable, "-B", "-O", "-m", "scripts.paper_controller", "init", str(tmp_path / "bad"), "wrong"],
        cwd=c.ROOT, capture_output=True, text=True, timeout=90,
    )
    assert result.returncode and "ordinary Python" in result.stderr
    assert not (tmp_path / "bad").exists()


def test_repeated_lock_recovery_and_integrity(owned):
    path, pin, clock = owned
    with closing(c.connect(path, write=True)) as holder:
        before = c.latest(path, pin)
        for _ in range(15):
            holder.execute("BEGIN EXCLUSIVE")
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                c.latest(path, pin)
            holder.rollback()
            after = next_tick(owned)
            assert after["seq"] == before["seq"] + 1
            before = after
        assert holder.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    clock[0] += 1
    c.claim(path, pin, "next")
    assert c.latest(path, pin)["books"] == before["books"]


def test_windows_venv_proxy_pid_is_not_worker_identity(owned, monkeypatch):
    path, pin, _ = owned
    state = c.latest(path, pin)
    c.write_json(path, "owner", dict(epoch="a", pid=os.getpid(), pin=pin))
    assert c.verified_owner(path, pin, state)
    assert not c.verified_owner(path, pin, dict(state, worker_pid=1234567))
    assert not c.verified_owner(path, pin, dict(state, epoch="old"))
    calls = [0]

    class Proxy:
        pid = 999999

        def poll(self):
            return None

    def launch(profile, expected, role, nonce):
        assert role == "serve" and profile == path and expected == pin
        calls[0] += 1
        c.write_json(path, "health", dict(launch_id=nonce, health="OK", supervisor_pid=123456))
        return Proxy()

    def held(profile, name):
        return bool(calls[0])

    monkeypatch.setattr(c, "_launch", launch)
    monkeypatch.setattr(c, "occupied", held)
    assert c.start(path, pin) == 123456
