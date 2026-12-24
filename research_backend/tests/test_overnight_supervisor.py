from pathlib import Path
import json, tempfile, unittest
from scripts.overnight_supervisor import _lock, _write_state, run

WED_OK = 1798034400000   # 2026-12-23 14:00 UTC (Wed)
WED_EXP = 1798058700000  # 2026-12-23 20:45 UTC (Wed)
SAT_OK = 1798293600000   # 2026-12-26 14:00 UTC (Sat)

def _snap(**kw):
    base = dict(state="RUNNING", order_authority=False, mode="PAPER", demo=True, flat=True,
                revision="r1", eligible=True, registered=True, profile="p1", plan="pl1", oldest=None, stopped=False)
    return base | kw

class Proc:
    def __init__(self, codes=(None,)): self.codes = iter(codes)
    def poll(self): return next(self.codes, 0)

class TestOvernightSupervisor(unittest.TestCase):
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
