"""Regression tests for the local verifier, with no terminal or operational storage."""

import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from scripts import verify_changes as runner
from scripts import market_collection as collection


def test_windows_and_linux_public_partition():
    workers = set(runner.LINUX_WORKERS)
    assert len(workers) == 4
    portable = {n.split("::")[0]+"::test_portable" for n in workers}
    portable.update(f"tests/test_unit_{i}.py::test_portable" for i in range(17))
    all_ids = sorted(workers | portable)
    assert collection.assignment(all_ids, "windows-public", windows=True) == portable
    for windows in (False, True):
        groups = [collection.assignment(all_ids, "backend" if not windows and i == 0 else f"backend-{i}",
                                        windows=windows) for i in range(6)]
        assert all(groups)
        assert sorted(n for group in groups for n in group) == (sorted(portable) if windows else all_ids)
        if windows:
            modules = sorted({n.split("::")[0] for n in all_ids})
            for index, group in enumerate(groups):
                assert group == {n for n in portable if n.split("::")[0] in modules[index::6]}
        else:
            assert workers <= groups[0]
        for missing in workers:
            with pytest.raises(AssertionError, match="Missing required integration test"):
                collection.assignment([n for n in all_ids if n != missing], "backend-0", windows=windows)


def test_worker_skip_cannot_pass_as_linux_evidence(tmp_path, monkeypatch):
    from types import SimpleNamespace
    session = SimpleNamespace(config=SimpleNamespace(option=SimpleNamespace(collectonly=False)), exitstatus=0)
    # Restore the real plugin before pytest records this test's call outcome.
    with monkeypatch.context() as local:
        local.setenv("TF_COLLECTION", str(tmp_path / "collection.json"))
        nodes = set(runner.LINUX_WORKERS)
        local.setattr(collection, "expected", nodes)
        local.setattr(collection, "seen", dict.fromkeys(nodes, 1))
        local.setattr(collection, "skips", {})
        collection.pytest_sessionfinish(session, 0)
        assert session.exitstatus == 0
        for node in nodes:
            session.exitstatus = 0
            local.setattr(collection, "skips", {node: "worker unavailable"})
            collection.pytest_sessionfinish(session, 0)
            assert session.exitstatus == 1


def test_pr65_correction_includes_both_workflows():
    mode, jobs = runner.select([
        "frontend/recording-e2e/recorder.ts", "frontend/src/RecordingHub.tsx",
        "frontend/comparison-e2e/recorded-pair.spec.ts", "scripts/verify_paired_snapshot_restart.py",
        "docs/MARKET_DATA_WINDOWS.md",
    ])
    assert mode == "targeted"
    assert len(jobs) == len(set(jobs)) == 5
    assert set(jobs) == {"recording", "offline", "unit", "build", "paired"}


@pytest.mark.parametrize("path", ["research_backend/app/db.py", "frontend/src/App.tsx",
                                  "requirements.lock", "frontend/package-lock.json", "unknown"])
def test_shared_and_unknown_files_expand_coverage(path):
    assert runner.select(["frontend/src/RecordingHub.tsx", path]) == ("full", runner.FULL)


def test_explicit_full_includes_pinned_data():
    mode, jobs = runner.select(["README.md"], full=True)
    assert mode == "full"
    assert {"backend", "midnight", "paired", "restart", *runner.BROWSERS} <= set(jobs)
    assert runner.select(["README.md"]) == ("diff-only", ())


def test_engine_change_checks_restart_and_browser():
    _, jobs = runner.select(["research_backend/app/recording_engine.py"])
    assert set(jobs) == {"recorder-backend", "restart", "recording", "offline"}


def test_rename_cannot_hide_removed_backend_file(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "ROOT", tmp_path)

    def git(*args):
        return runner.git("-c", "user.name=Local Test", "-c", "user.email=test@example.invalid",
                          "-c", "commit.gpgsign=false", *args)

    git("init", "-q")
    (tmp_path / "shared.py").write_text("data = 1\n")
    git("add", "shared.py")
    git("commit", "-qm", "base")
    base = runner.clean_head()
    git("mv", "shared.py", "README.md")
    with pytest.raises(ValueError, match="clean worktree"):
        runner.clean_head()
    git("commit", "-qm", "rename")
    head = runner.clean_head()
    _, paths = runner.changes(base, head)
    assert set(paths) == {"shared.py", "README.md"}
    assert runner.select(paths)[0] == "full"
    with pytest.raises(subprocess.CalledProcessError):
        runner.changes(head, base)
    with pytest.raises(ValueError, match="No changes"):
        runner.changes(head, head)


def test_browser_settings_and_output_isolation(tmp_path):
    pairs = runner.allocate_ports(8)
    assert len({port for pair in pairs for port in pair}) == 16
    for job in (*runner.BROWSERS, "offline"):
        _, command = runner.command(job, tmp_path / job, 3)
        assert "--workers=1" in command and "--retries=0" in command
        assert str(tmp_path / job / "playwright") in command
        assert ("--repeat-each=3" in command) == (job == "recording")


def test_real_child_is_offline_and_isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADEFORGE_MT5_TERMINAL", "operator")
    monkeypatch.setenv("TRADEFORGE_STORAGE", "operator")
    monkeypatch.setenv("TRADEFORGE_T10_CHART", "1")
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k nothing")
    env = runner.environment(tmp_path, ("8020", "4190"))
    assert Path(env["TRADEFORGE_STORAGE"]) == tmp_path / "offline"
    assert env["TRADEFORGE_E2E_PYTHON"] == sys.executable
    assert not {"TRADEFORGE_MT5_TERMINAL", "TRADEFORGE_T10_CHART", "PYTEST_ADDOPTS"} & env.keys()
    subprocess.run([sys.executable, "-c",
                    "import sys; assert 'MetaTrader5' in sys.modules and sys.modules['MetaTrader5'] is None"],
                   env=env, check=True)
    assert os.environ["TRADEFORGE_STORAGE"] == "operator"


@pytest.mark.parametrize("job", ["paired", "midnight"])
def test_missing_source_is_blocked(job, tmp_path, monkeypatch):
    monkeypatch.delenv(runner.SOURCES[job], raising=False)
    row = runner.execute(job, tmp_path, ("8020", "4190"), 1)
    assert runner.SOURCES[job] in row["reason"]
    assert runner.verdict([row, {"status": "PASS"}]) == "BLOCKED"


def test_failure_is_preserved_with_log(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "command", lambda *args: (
        tmp_path, [sys.executable, "-c", "print('first failure'); raise SystemExit(7)"]))
    failed = runner.execute("probe", tmp_path, ("8020", "4190"), 1)
    assert failed["exit_code"] == 7
    assert "first failure" in (tmp_path / "probe/run.log").read_text()
    assert runner.verdict([failed, {"status": "BLOCKED"}, {"status": "PASS"}]) == "FAIL"


def test_missing_numerical_inputs_cannot_pass(tmp_path):
    report = tmp_path / "test.xml"
    report.write_text('<testsuite><testcase><skipped message="missing inputs"/></testcase></testsuite>')
    assert runner.test_counts(report) == (1, ["missing inputs"], ["missing inputs"])


def test_missing_test_results_cannot_pass(tmp_path):
    report = tmp_path / "test.xml"
    report.write_text("<testsuite/>")
    with pytest.raises(ValueError, match="No tests"):
        runner.test_counts(report)


def test_alert_fix_runs_watch_regressions_without_repeating_unrelated_suites(tmp_path):
    paths = ["research_backend/app/recording_alerts.py", "frontend/src/RecordingWatch.tsx",
             "docs/RECORDING_SIGNAL_MONITOR.md", "research_backend/tests/test_recording_watch.py",
             "frontend/recording-e2e/inbox.spec.ts", "scripts/verify_changes.py"]
    mode, jobs = runner.select(paths)
    assert mode == "targeted"
    assert set(jobs) == {"runner", "unit", "build", "recording", "offline", "recorder-backend", "restart"}
    _, args = runner.command("recorder-backend", tmp_path, 1)
    assert args.count("research_backend/tests/test_recording_watch.py") == 1
    assert runner.select(paths + ["research_backend/app/main.py"]) == ("full", runner.FULL)


def test_linux_scope_excludes_private_inputs_and_keeps_reopen(tmp_path, monkeypatch):
    assert set(runner.LINUX) == (set(runner.FULL) - {"paired", "midnight"}) | {"midnight-fixtures"}
    _, command = runner.command("midnight-fixtures", tmp_path, 1)
    assert "--fixtures-only" in command and "--data" not in command
    for name in runner.SOURCES.values():
        monkeypatch.setenv(name, "missing")
    env = runner.environment(tmp_path, ("8001", "4101"))
    assert not set(runner.SOURCES.values()).intersection(env)


def test_fixture_skip_policy_is_scoped_to_t10(tmp_path):
    report = tmp_path / "results.xml"
    report.write_text("""
    <testsuite>
      <testcase classname="research_backend.tests.test_t10_numerical_acceptance">
        <skipped message="Set TRADEFORGE_T10_SOURCE_STORAGE to the original pinned archive storage root"/>
      </testcase>
      <testcase classname="tests.test_other"><skipped message="missing"/></testcase>
    </testsuite>""")
    assert runner.test_counts(report, fixtures=True)[2] == ["missing"]
    assert len(runner.test_counts(report)[2]) == 2


def _check_recovery(path, *, windows=os.name == "nt"):
    import sqlite3
    from contextlib import closing

    transient = {sqlite3.SQLITE_IOERR_SHMOPEN, sqlite3.SQLITE_IOERR_SHMLOCK,
                 sqlite3.SQLITE_IOERR_SHMMAP, sqlite3.SQLITE_IOERR_SHMSIZE,
                 sqlite3.SQLITE_IOERR_LOCK}
    deadline = time.monotonic() + 2
    while True:
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as reopened:
                assert reopened.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                assert reopened.execute("SELECT * FROM evidence").fetchall() == [(1,)]
                reopened.execute("BEGIN IMMEDIATE")
                reopened.rollback()
            return
        except sqlite3.OperationalError as exc:
            remaining = deadline - time.monotonic()
            if not windows or getattr(exc, "sqlite_errorcode", None) not in transient or remaining <= 0:
                exc.add_note(f"SQLite recovery code {getattr(exc, 'sqlite_errorcode', None)} "
                             f"({getattr(exc, 'sqlite_errorname', None)})")
                raise
            print("Awaiting Windows WAL release", exc.sqlite_errorcode)
            time.sleep(min(0.05, remaining))


@pytest.mark.parametrize("windows,code,retry", [
    (True, "SQLITE_IOERR_SHMOPEN", True), (True, "SQLITE_IOERR_SHMLOCK", True),
    (True, "SQLITE_IOERR_SHMMAP", True), (True, "SQLITE_IOERR_SHMSIZE", True),
    (True, "SQLITE_IOERR_LOCK", True), (False, "SQLITE_IOERR_LOCK", False),
    (True, "SQLITE_IOERR", False), (True, "SQLITE_IOERR_READ", False),
    (True, "SQLITE_CORRUPT", False),
])
def test_recovery_retry_scope(tmp_path, monkeypatch, windows, code, retry):
    import sqlite3
    from unittest.mock import Mock

    error = sqlite3.OperationalError("fixture")
    error.sqlite_errorcode = getattr(sqlite3, code)
    handle = Mock()
    handle.execute.side_effect = error
    connect = Mock(return_value=handle)
    clock = Mock(side_effect=[0, 1, 3])
    sleep = Mock()
    monkeypatch.setattr(sqlite3, "connect", connect)
    monkeypatch.setattr(sys.modules[__name__], "time", Mock(monotonic=clock, sleep=sleep))
    with pytest.raises(sqlite3.OperationalError):
        _check_recovery(tmp_path / "fixture", windows=windows)
    assert connect.call_count == handle.close.call_count == 1 + int(retry)
    assert sleep.call_count == int(retry)


@pytest.mark.parametrize("attempt", range(3))
def test_native_verifier_port_release_and_sqlite_recovery(tmp_path, attempt):
    """A killed offline helper must release its socket, file handles and transaction."""
    import socket
    import sqlite3
    from contextlib import closing

    path=tmp_path/"isolated workspace"/"research"/"tradeforge.sqlite3"
    path.parent.mkdir(parents=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE evidence(id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO evidence VALUES(1)")
        db.commit()
    child="""
import os,socket,sqlite3,sys
assert sys.modules['MetaTrader5'] is None
db=sqlite3.connect(sys.argv[1])
db.execute('BEGIN IMMEDIATE')
db.execute('INSERT INTO evidence VALUES(2)')
s=socket.socket()
s.bind(('127.0.0.1',0))
s.listen()
print(os.getpid(),s.getsockname()[1],flush=True)
sys.stdin.readline()
"""
    # A Windows venv launcher can exit before the interpreter it started.
    # This stdlib-only helper must own the handles in the process we wait on.
    executable = sys._base_executable if os.name == "nt" else sys.executable
    proc=subprocess.Popen([executable,"-c",child,str(path)],env=runner.environment(tmp_path,runner.allocate_ports(1)[0]),
                          stdout=subprocess.PIPE,stdin=subprocess.PIPE,text=True)
    with proc:
        try:
            owner_pid, port = map(int, proc.stdout.readline().split())
            assert owner_pid == proc.pid, "Must terminate and wait for the socket and SQLite owner"
            with closing(sqlite3.connect(path,timeout=0)) as other:
                assert other.execute("SELECT * FROM evidence").fetchall()==[(1,)]
                with pytest.raises(sqlite3.OperationalError,match="locked"):
                    other.execute("BEGIN IMMEDIATE")
        finally:
            proc.terminate()
            proc.wait(timeout=10)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1",port))
    # On Windows a terminated process can leave its shared memory mapping
    # pending release after wait(). Reopen only for transient WAL handle errors.
    # No write, repair or replacement of the killed helper's files is allowed.
    _check_recovery(path)
    # On Windows an open SQLite handle would prevent this rename.
    assert path.rename(path.with_suffix(".restored")).is_file()
