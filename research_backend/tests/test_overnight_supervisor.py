from pathlib import Path
import json, tempfile, unittest

import pytest
import sqlite3

from scripts.overnight_supervisor import _lock, _write_state, run

WED_OK = 1798034400000   # 2026-12-23 14:00 UTC (Wed)
WED_EXP = 1798058700000  # 2026-12-23 20:45 UTC (Wed)
WED_CUTOFF = WED_EXP - 300000
SAT_OK = 1798293600000   # 2026-12-26 14:00 UTC (Sat)

def _snap(**kw):
    base = dict(state="RUNNING", order_authority=False, mode="PAPER", demo=True, flat=True,
                revision="r1", eligible=True, registered=True, profile="p1", plan="pl1", oldest=None, stopped=False)
    return base | kw

class Proc:
    def __init__(self, codes=(None,)): self.codes = iter(codes)
    def poll(self): return next(self.codes, 0)


def test_stalled_worker_cannot_resume_with_stale_or_mismatched_progress(tmp_path):
    day = "2026-12-23"
    folder = tmp_path / day
    folder.mkdir()
    now = [WED_OK]
    child = Proc([None] * 6 + [0])
    child.writer_token = "expected"
    launches = []
    book = dict(writer="expected", started_ms=WED_OK, run="model", updated_ms=WED_OK,
                control_revision="r1", control_state="RUNNING", status="MONITORING",
                version=3, order_authority=False, diagnostic_only=True, config={"revision":"pl1"})
    observed = []

    def advance(_):
        state = json.loads((tmp_path / "supervisor.json").read_bytes())
        gate = json.loads((tmp_path / "admission.json").read_bytes())
        observed.append((state["worker_health"], state["worker_age_ms"], gate["blocked"]))
        n = len(observed)
        if n == 7:
            (tmp_path / "stop").touch()
            return
        now[0] = WED_OK + (30_000, 30_001, 31_000, 32_000, 33_000, 34_000)[n-1]
        update = ({}, {}, dict(writer="other"), dict(run="other"),
                  dict(updated_ms=now[0]+1), {})[n-1]
        stamp = book["updated_ms"] if n < 3 else now[0]
        value = dict(book, updated_ms=stamp, protected_ms=stamp)
        (folder / "book.json").write_text(json.dumps(value | update))

    def spawn():
        launches.append(True)
        return child

    assert run(tmp_path, _snap, None, spawn, None, clock=lambda: now[0], sleep=advance) == "manual_stop"
    assert launches == [True]
    assert observed == [
        ("starting", None, True), ("fresh", 30_000, False), ("stale", 30_001, True),
        ("wrong_writer", 0, True), ("wrong_session", 0, True),
        ("clock_reversed", -1, True), ("fresh", 0, False),
    ]


def test_existing_writer_lock_never_spawns_a_second_worker(tmp_path):
    lock = sqlite3.connect(tmp_path / "worker.sqlite3")
    try:
        lock.execute("BEGIN IMMEDIATE")
        phase = run(tmp_path, _snap, None, lambda: pytest.fail("duplicate spawn"),
                    None, clock=lambda: WED_OK, once=True)
        assert phase == "worker_busy"
        assert json.loads((tmp_path / "supervisor.json").read_bytes())["retries"] == 0
    finally:
        lock.close()


def test_missing_progress_after_startup_degrades_even_with_healthy_desk(tmp_path):
    now = [WED_OK]
    observed = []
    def advance(_):
        state = json.loads((tmp_path / "supervisor.json").read_bytes())
        observed.append((state["phase"], state["worker_health"], state["admissions_blocked"]))
        now[0] += 30_001
        if len(observed) == 2:
            (tmp_path / "stop").touch()
    assert run(tmp_path, _snap, None, Proc, None, clock=lambda: now[0], sleep=advance) == "manual_stop"
    assert observed == [("running", "starting", True), ("degraded", "missing", True)]

@pytest.mark.parametrize(("settings", "drain"), [
    ({}, False),
    (dict(demo=False, state="PAUSED"), False),
    (dict(demo=False), True),
    (dict(eligible=False), True),
    (dict(state="OFF"), True),
], ids=["verified", "paused", "unverified", "ineligible", "off"])
def test_orphan_requires_verified_desk_to_resume(tmp_path, settings, drain):
    day = "2026-12-23"
    observed = []
    snap = _snap(oldest=day, registered=False, **settings)
    phase = run(tmp_path, lambda: snap, lambda *_: pytest.fail("renewal"),
                lambda: observed.append((tmp_path / day / "stop").exists()), None,
                allow_renewal=True, clock=lambda: WED_OK, once=True)
    assert (phase, observed) == ("orphan_protect", [drain])


class TestOvernightSupervisor(unittest.TestCase):

    def test_cutoff_waits_for_next_day_without_retries(self):
        with tempfile.TemporaryDirectory() as d:
            b, now, phases, launches = Path(d), [WED_CUTOFF], [], []

            def advance(_):
                state = json.loads((b / "supervisor.json").read_text())
                phases.append((state["phase"], state["retries"]))
                if len(phases) == 5:
                    now[0] = WED_OK + 86400000
                if len(phases) == 6:
                    (b / "stop").touch()
                self.assertLess(len(phases), 7)

            def spawn():
                launches.append(now[0])
                return Proc((0,))

            end = run(b, _snap, None, spawn, None, continuous=True,
                      clock=lambda: now[0], sleep=advance)
            self.assertEqual(end, "manual_stop")
            self.assertEqual(phases, [("expired_day", 0)] * 5 + [("running", 0)])
            self.assertEqual(launches, [WED_OK + 86400000])

    def test_cutoff_blocks_renewal_but_active_worker_drains_at_2044(self):
        with tempfile.TemporaryDirectory() as d:
            b, now, calls = Path(d), [WED_CUTOFF - 1], []
            phase = run(b, lambda: _snap(registered=False, cutoff_before_ms=360000),
                        lambda *_: calls.append("renew"), lambda: calls.append("spawn"),
                        None, allow_renewal=True, clock=lambda: now[0], once=True)
            self.assertEqual((phase, calls), ("expired_day", []))
            self.assertEqual(run(b, lambda: _snap(cutoff_before_ms=None), None, None, None,
                                 clock=lambda: now[0], once=True), "invalid_snapshot")

            def advance(_):
                calls.append(json.loads((b / "supervisor.json").read_text())["phase"])
                self.assertEqual((b / "2026-12-23" / "stop").exists(), len(calls) == 3)
                now[0] = WED_CUTOFF if len(calls) == 1 else WED_EXP - 60000
                self.assertLess(len(calls), 4)

            run(b, _snap, None, lambda: Proc((None, None, 0)), None,
                clock=lambda: now[0], sleep=advance)
            self.assertEqual(calls, ["running", "running", "draining"])

    def test_reinspection_reaches_cutoff(self):
        with tempfile.TemporaryDirectory() as d:
            now, calls = [WED_CUTOFF - 1], []

            def inspect():
                if calls:
                    now[0] = WED_CUTOFF
                return _snap(registered=bool(calls))

            def renew(*_):
                calls.append("renew")
                return True

            phase = run(Path(d), inspect, renew, lambda: calls.append("spawn"), None,
                        allow_renewal=True, clock=lambda: now[0], once=True)
            self.assertEqual((phase, calls), ("expired_day", ["renew"]))

    def test_normal_renew_and_publish(self):
        with tempfile.TemporaryDirectory() as d:
            b, calls, s = Path(d), [], [_snap(registered=False)]
            def renew(snap, day): calls.append(("renew", day)); s.append(_snap(registered=True)); return True
            def spawn(): calls.append(("spawn",)); return Proc()
            def pub(day): calls.append(("pub", day))
            self.assertEqual(run(b, lambda: s.pop(0), renew, spawn, pub, allow_renewal=True, clock=lambda: WED_OK, once=True), "running")
            self.assertEqual(calls, [("renew", "2026-12-23"), ("spawn",)])
            st = json.loads((b / "supervisor.json").read_text())
            self.assertEqual((st["phase"], st["day"], st["retries"], st["last_heartbeat"]), ("running", "2026-12-23", 0, WED_OK))
            self.assertEqual(run(b, lambda: _snap(stopped=True), renew, spawn, pub, clock=lambda: WED_OK, once=True), "stopped")
            self.assertEqual(run(b, lambda: _snap(stopped=True), renew, spawn, pub, clock=lambda: WED_OK, once=True), "stopped")
            self.assertEqual(calls[-1], ("pub", "2026-12-23"))
            self.assertEqual(sum(1 for c in calls if c[0] == "pub"), 1)

    def test_manual_stop_and_emergency_drain_without_kill(self):
        with tempfile.TemporaryDirectory() as d:
            b, spawns = Path(d), []
            (b / "stop").write_text("manual\n")
            self.assertEqual(run(b, _snap, lambda *_: None, lambda: spawns.append(1), lambda *_: None, clock=lambda: WED_OK, once=True), "manual_stop")
            self.assertTrue((b / "stop").exists()); self.assertEqual(spawns, [])
        with tempfile.TemporaryDirectory() as d:
            b, seq, sleeps = Path(d), [_snap(), _snap(state="EMERGENCY"), _snap(state="EMERGENCY")], 0
            def sleep(_): nonlocal sleeps; sleeps += 1
            p = Proc((None, 0))
            phase = run(b, lambda: seq.pop(0), lambda *_: None, lambda: p, lambda *_: None, clock=lambda: WED_OK, sleep=sleep)
            self.assertEqual(phase, "emergency"); self.assertTrue((b / "2026-12-23" / "stop").exists()); self.assertEqual(sleeps, 2)

    def test_missing_registry_and_orphan_and_caps(self):
        with tempfile.TemporaryDirectory() as d:
            b, calls = Path(d), []
            self.assertEqual(run(b, lambda: _snap(registered=False), lambda *_: calls.append("r"), lambda: calls.append("s"), lambda *_: None, clock=lambda: WED_OK, once=True), "missing_registry")
            self.assertEqual(run(b, lambda: _snap(order_authority=True), lambda *_: None, lambda: calls.append("s"), lambda *_: None, clock=lambda: WED_OK, once=True), "invalid_snapshot")
            self.assertEqual(run(b, _snap, lambda *_: None, lambda: calls.append("s"), lambda *_: None, clock=lambda: SAT_OK, once=True), "weekend")
            self.assertEqual(run(b, _snap, lambda *_: None, lambda: calls.append("s"), lambda *_: None, clock=lambda: WED_EXP, once=True), "clock_reversed")
            self.assertEqual(run(b/"expiry", _snap, lambda *_: None, lambda: calls.append("s"), lambda *_: None, clock=lambda: WED_EXP, once=True), "expired_day")
            self.assertEqual(calls, [])
            (b / "stop").write_text("manual\n")
            self.assertEqual(run(b, lambda: _snap(state="EMERGENCY", oldest="2026-12-22", registered=False), lambda *_: calls.append("r"), lambda: (calls.append("o"), Proc())[1], lambda *_: None, clock=lambda: SAT_OK, once=True), "orphan_protect")
            self.assertEqual(calls, ["o"]); self.assertTrue((b / "2026-12-22" / "stop").exists())
        with tempfile.TemporaryDirectory() as d:
            b, n = Path(d), 0
            def spawn(): nonlocal n; n += 1; return Proc()
            phases = [run(b, _snap, lambda *_: None, spawn, lambda *_: None, clock=lambda: WED_OK, once=True) for _ in range(5)]
            self.assertEqual((n, phases[-1]), (4, "max_restarts"))
            self.assertEqual(run(b, lambda: _snap(profile="other"), lambda *_: None, spawn, lambda *_: None, clock=lambda: WED_OK, once=True), "pin_mismatch")

        # A pause suppresses the MT5 probe. It must not request liquidation.
        # The daily drain must leave continuous supervision armed for tomorrow.
        with tempfile.TemporaryDirectory() as d:
            b, launches, phases = Path(d), [], []
            now = [WED_OK]
            resumed = _snap(revision="r3", previous="r2")
            seq = [_snap(), _snap(state="PAUSED", demo=False, revision="r2", previous="r1"),
                   resumed, resumed, dict(resumed, stopped=True), resumed, resumed]

            def spawn_next():
                launches.append(now[0])
                return Proc((None, None, None, 0) if len(launches) == 1 else (0,))

            def advance(_):
                phases.append(json.loads((b / "supervisor.json").read_text())["phase"])
                if len(phases) <= 3:
                    self.assertFalse((b / "2026-12-23" / "stop").exists())
                if len(phases) == 3:
                    now[0] = WED_EXP
                if len(phases) == 5:
                    now[0] = WED_OK + 86400000
                if len(phases) == 6:
                    (b / "stop").touch()
                self.assertLess(len(phases), 7)

            end = run(b, lambda: seq.pop(0), None, spawn_next, lambda _: None, continuous=True,
                      clock=lambda: now[0], sleep=advance)
            self.assertEqual(end, "manual_stop")
            self.assertEqual(phases, ["running", "paused_protect", "running", "draining", "stopped", "running"])
            self.assertEqual(launches, [WED_OK, WED_OK + 86400000])

    def test_duplicate_ownership(self):
        with tempfile.TemporaryDirectory() as d:
            b = Path(d); _write_state(b, "running", WED_OK, "2026-12-23", 0)
            conn, _ = _lock(b)
            try:
                calls = []
                self.assertEqual(run(b, _snap, lambda *_: None, lambda: calls.append("s"), lambda *_: None, clock=lambda: WED_OK, once=True), "duplicate_owner")
                self.assertEqual(calls, [])
                self.assertEqual(json.loads((b / "supervisor.json").read_text())["phase"], "running")
            finally: conn.close()
