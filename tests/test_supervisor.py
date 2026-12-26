"""Supervisor ownership and recovery on synthetic local stores only."""
import json
import socket
import subprocess
import sys
from time import monotonic, sleep
from unittest.mock import Mock

import pytest

from scripts import supervisor
from tradeforge import supervisor_lock as lock


@pytest.fixture
def profile(tmp_path, monkeypatch):
    root = tmp_path / "synthetic"
    monkeypatch.setenv("TRADEFORGE_STORAGE", str(root))
    monkeypatch.setenv("TRADEFORGE_DATA_DIR", str(root / "research"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    return root


def test_opt_in_pause_stop_and_recovery(profile, monkeypatch):
    assert supervisor.control(profile, "status")["intent"] == "DISABLED"
    assert not profile.exists()
    monkeypatch.setattr(supervisor, "spawn", Mock(side_effect=AssertionError))
    for action, state in (("watch", "DISABLED"), ("pause", "PAUSED"), ("stop", "STOPPED")):
        assert supervisor.control(profile, action)["intent"] == state
        assert supervisor.control(profile, "watch")["state"] == "STOPPED"
        if state != "DISABLED":
            with pytest.raises(RuntimeError, match="resume"):
                supervisor.control(profile, "start")
    monkeypatch.setenv("TRADEFORGE_DATA_DIR", str(profile / "elsewhere"))
    with pytest.raises(RuntimeError, match="standard research"):
        supervisor.profile()


def test_corrupt_or_copied_intent_cannot_enable_recovery(profile):
    supervisor.control(profile, "pause")
    path = profile / ".runtime" / "intent.json"
    other = profile.parent / "other"
    (other / ".runtime").mkdir(parents=True)
    (other / ".runtime" / "intent.json").write_bytes(path.read_bytes())
    with pytest.raises(RuntimeError, match="foreign"):
        supervisor.control(other, "watch")
    path.write_text("{")
    with pytest.raises(RuntimeError, match="Invalid"):
        supervisor.control(profile, "watch")


def test_managed_work_requires_live_parent_acknowledgement_and_current_intent(profile, monkeypatch):
    assert lock.worker_allowed(profile)
    with lock.exclusive(profile, "command"):
        desired = lock.set_intent(profile, "RUNNING", 8000)
    for name in ("_generation", "_revision", "_deadline"):
        monkeypatch.setattr(lock, name, getattr(lock, name))
    now = 100
    monkeypatch.setattr(lock, "monotonic", lambda: now)
    lock.arm("a", desired.revision)
    assert lock.managed() and lock.generation() == "a"
    assert not lock.worker_allowed(profile)
    lock.acknowledge(now + 10)
    assert lock.worker_allowed(profile)
    now += 11
    assert not lock.worker_allowed(profile)
    lock.acknowledge(now + 10)
    supervisor.control(profile, "pause")
    assert not lock.worker_allowed(profile)
    with lock.exclusive(profile, "command"):
        lock.set_intent(profile, "RUNNING", 8000)
    assert not lock.worker_allowed(profile)


def test_parent_channel_never_renews_a_delayed_lease_and_clears_it_on_eof(monkeypatch):
    server = Mock()
    monkeypatch.setattr(lock, "_deadline", 0)
    monkeypatch.setattr(supervisor.sys, "stdin", Mock())
    monkeypatch.setattr(lock, "monotonic", lambda: 100)
    signals = iter([supervisor.LEASE.pack(90), supervisor.LEASE.pack(105), b""])
    deadlines = []

    def read(*args):
        deadlines.append(lock._deadline)
        return next(signals)

    monkeypatch.setattr(supervisor.os, "read", read)
    supervisor._channel(server)
    assert deadlines == [0, 90, 105]
    assert lock._deadline == 0 and server.should_exit is True


def test_stale_watchdog_evidence_cannot_hide_a_remaining_owner(profile):
    assert supervisor.control(profile, "pause")["state"] == "STOPPED"
    with lock.api_owner(profile / "research"):
        assert supervisor.control(profile, "status")["state"] == "DEGRADED"
        assert supervisor.control(profile, "watch")["state"] == "DEGRADED"
    with lock.exclusive(profile, "child"):
        assert supervisor.control(profile, "status")["state"] == "DEGRADED"
        (profile / ".runtime" / "intent.json").unlink()
        assert supervisor.control(profile, "status")["state"] == "DEGRADED"


def test_mounted_delegation_cannot_be_reused_by_another_api(profile):
    for data in (profile / "research", profile):
        with lock.api_owner(profile, data):
            with pytest.raises(lock.Busy), lock.api_owner(profile, data):
                pass
            with lock.api_owner(data):
                with pytest.raises(lock.Busy), lock.api_owner(data):
                    pass
        with lock.api_owner(profile):
            with pytest.raises(lock.Busy), lock.api_owner(profile):
                pass


def test_wrong_generation_and_unready_responses_fail_closed(monkeypatch):
    conn = Mock()
    response = conn.getresponse.return_value
    response.status = 200
    response.read.return_value = b'{"mode":"observation","generation":"fresh","status":"ready"}'
    monkeypatch.setattr(supervisor.http.client, "HTTPConnection", Mock(return_value=conn))
    assert not supervisor.healthy(8000, "other")
    assert supervisor.healthy(8000, "fresh")
    response.status = 503
    assert not supervisor.healthy(8000, "fresh")
    response.status = 200
    response.read.return_value = b"invalid"
    assert not supervisor.healthy(8000, "fresh")


def test_occupied_port_never_terminates_or_contacts_unrelated_process(profile, monkeypatch):
    monkeypatch.setattr(supervisor, "healthy", Mock(side_effect=AssertionError))
    with socket.socket() as sock:
        sock.bind((supervisor.HOST, 0))
        sock.listen()
        port = sock.getsockname()[1]
        with lock.exclusive(profile, "command"):
            desired = lock.set_intent(profile, "RUNNING", port)
        proc = supervisor.spawn(profile, "temporary", desired.revision)
        proc.stdin.close()
        assert proc.wait(timeout=20) == 2
        assert not (profile / ".runtime" / "listener.json").exists()
        assert sock.getsockname()[1] == port


def wait_ready(root, process):
    until = monotonic() + 45
    while monotonic() < until:
        assert process.poll() is None
        result = supervisor.status(root)
        if result["state"] == "READY":
            return result
        sleep(0.15)
    pytest.fail(f"Timed out waiting for local observation API. Last status {result}")


def test_lost_watchdog_cannot_leave_a_ready_owner(profile):
    with socket.socket() as sock:
        sock.bind((supervisor.HOST, 0))
        port = sock.getsockname()[1]
    # The disposable parent exits without cleanup after the API acknowledges readiness.
    code = """
import os, sys
from scripts import supervisor as s
s.CHECK_SECONDS = 0.2
publish = s.Watchdog.publish
def exit_on_ready(self, state, *args):
    publish(self, state, *args)
    if state == 'READY':
        os._exit(31)
s.Watchdog.publish = exit_on_ready
s.control(s.profile(), 'start', int(sys.argv[1]))
"""
    process = subprocess.Popen([sys.executable, "-B", "-c", code, str(port)], cwd=supervisor.ROOT)
    try:
        assert process.wait(timeout=45) == 31
        assert lock.intent(profile) == "RUNNING"
        assert supervisor.status(profile)["state"] == "DEGRADED"
    finally:
        supervisor.control(profile, "stop")
        process.wait(timeout=30)
    until = monotonic() + 20
    while supervisor.status(profile)["state"] != "STOPPED" and monotonic() < until:
        sleep(0.1)
    assert supervisor.status(profile)["state"] == "STOPPED"


def test_watchdog_recovers_child_preserves_pause_and_requires_explicit_resume(profile):
    with socket.socket() as sock:
        sock.bind((supervisor.HOST, 0))
        port = sock.getsockname()[1]
    # A disposable first child exits immediately. Retry launches the real ASGI
    # subprocess with the same interpreter, profile and anonymous parent pipe.
    start = """
import subprocess, sys
from scripts import supervisor as s
s.CHECK_SECONDS = 0.2
def crash_once(*args):
    s.spawn = real_spawn
    return subprocess.Popen([sys.executable, '-B', '-c', 'raise SystemExit(5)'],
                            stdin=subprocess.PIPE)
real_spawn = s.spawn
s.spawn = crash_once
s.control(s.profile(), 'start', int(sys.argv[1]))
"""
    proc = subprocess.Popen([sys.executable, "-B", "-c", start, str(port)], cwd=supervisor.ROOT)
    try:
        first = wait_ready(profile, proc)
        assert supervisor.healthy(port, first["generation"])
        assert first["jobs"] == "disabled"
        history = json.loads((profile / ".runtime" / "status.json").read_bytes())["transitions"]
        assert any(event["event"]["next_retry"] for event in history)
        for root in (profile, profile / "research"):
            with pytest.raises(lock.Busy), lock.api_owner(root):
                pass
        with pytest.raises(lock.Busy):
            supervisor.control(profile, "start")
        assert lock.intent(profile) == "RUNNING"
    finally:
        supervisor.control(profile, "pause")
        assert proc.wait(timeout=30) == 0
    assert supervisor.control(profile, "watch") == {"intent": "PAUSED", "state": "STOPPED"}
    assert not supervisor.healthy(port, first["generation"])
    with lock.api_owner(profile, profile / "research"):
        assert lock.intent(profile) == "PAUSED"
    proc = subprocess.Popen([sys.executable, "-B", "-m", "scripts.supervisor", "resume"],
                            cwd=supervisor.ROOT)
    try:
        next_status = wait_ready(profile, proc)
        assert next_status["generation"] != first["generation"]
        assert next_status["port"] == port
    finally:
        supervisor.control(profile, "stop")
        assert proc.wait(timeout=30) == 0
    assert lock.intent(profile) == "STOPPED"
    assert supervisor.control(profile, "watch")["state"] == "STOPPED"


def test_exclusive_rejects_hardlink_lock_file(profile):
    import os

    runtime_dir = profile / ".runtime"
    runtime_dir.mkdir(parents=True)
    external = profile / "external.txt"
    external.write_bytes(b"fixture")
    lock_path = runtime_dir / "command.lock"
    os.link(external, lock_path)
    with pytest.raises(RuntimeError, match="Invalid supervisor file"):
        with lock.exclusive(profile, "command"):
            pass


def test_write_json_retry_exhaustion_cleans_temp_file(profile, monkeypatch):
    runtime_dir = profile / ".runtime"
    runtime_dir.mkdir(parents=True)
    attempts = []
    sleeps = []

    monkeypatch.setattr(lock.os, "name", "nt")
    monkeypatch.setattr(lock, "sleep", lambda seconds: sleeps.append(seconds))

    def always_deny(src, dst):
        attempts.append((src, dst))
        raise PermissionError("locked")

    monkeypatch.setattr(lock.os, "replace", always_deny)
    with pytest.raises(PermissionError, match="locked"):
        lock.write_json(profile, "intent.json", {"state": "PAUSED"})
    assert len(attempts) == 5 and sleeps == [0.02] * 4
    assert list(runtime_dir.glob("*.tmp")) == []


def test_write_json_posix_fsyncs_parent_directory(profile, monkeypatch):
    runtime_dir = profile / ".runtime"
    runtime_dir.mkdir(parents=True)
    events = []
    real_open = lock.os.open
    real_fsync = lock.os.fsync
    real_close = lock.os.close

    monkeypatch.setattr(lock.os, "name", "posix")

    def spy_open(path, flags, *args):
        if path == runtime_dir:
            events.append(("open_dir", flags))
            return 9999
        return real_open(path, flags, *args)

    def spy_fsync(fd):
        events.append(("fsync", fd))
        if fd == 9999:
            return None
        return real_fsync(fd)

    def spy_close(fd):
        events.append(("close", fd))
        if fd == 9999:
            return None
        return real_close(fd)

    monkeypatch.setattr(lock.os, "open", spy_open)
    monkeypatch.setattr(lock.os, "fsync", spy_fsync)
    monkeypatch.setattr(lock.os, "close", spy_close)
    lock.write_json(profile, "status.json", {"ok": True})
    assert ("open_dir", lock.os.O_RDONLY) in events
    assert ("fsync", 9999) in events
    assert ("close", 9999) in events
    assert json.loads((runtime_dir / "status.json").read_text()) == {"ok": True}
