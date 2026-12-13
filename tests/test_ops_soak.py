"""Offline eight-hour recorder and forward replay with a fresh-process ledger check."""

import json
import os
import subprocess
import sys
from pathlib import Path

from research_backend.app import db, quote_recording, tick_capture
from research_backend.app import forward_store as store
from research_backend.app.forward_engine import Request
from research_backend.app.portfolio_risk import Command
from research_backend.app.tick_history import Tick
from research_backend.tests.portfolio_fixture import BASE, LIMITS


def test_full_session_overlap_restart_and_final_exit(tmp_path, monkeypatch):
    profile = tmp_path / "research"
    profile.mkdir()
    monkeypatch.setattr(db, "DATABASE", profile / "tradeforge.sqlite3")
    db.initialize()
    stamp = BASE
    monkeypatch.setattr(quote_recording, "now_ms", lambda: stamp)
    monkeypatch.setattr(tick_capture, "time_ns", lambda: stamp * 1000000)
    monkeypatch.setattr(store, "now", lambda: stamp)
    key = quote_recording.claim(
        quote_recording.RecordingConfig(mode="TICKS", symbols=["EURUSD"], minutes=480)
    )
    carry = []
    for n in range(960):
        stamp += 30000
        window = tick_capture.next_window(key, stamp)
        fresh = [
            Tick("EURUSD", t, t, stamp, 0, 1.10000, 1.10010, 0.0, 0, 0.0, 6)
            for t in range(window.cursor + 1, window.end, 300)
        ]
        assert tick_capture.commit(window, "fixture", carry + fresh) == (n < 959)
        carry = [t for t in fresh if t.market_utc_ms >= window.end - 2000]
        if n == 0:
            run = store.create(
                Request(
                    command_id="test-ops-soak-account",
                    recording=key,
                    mode="FORWARD",
                    name="Duration",
                    limits=LIMITS,
                )
            )["id"]
            store.command(
                run,
                Command.model_validate(
                    {
                        "command_id": "test-ops-soak-submit",
                        "revision": 0,
                        "action": "ORDER",
                        "order": {
                            "symbol": "EURUSD",
                            "side": "BUY",
                            "kind": "MARKET",
                            "stop_points": 100,
                            "target_points": 200,
                            "expiry_seconds": 120,
                        },
                    }
                ),
            )
        else:
            assert store.step(run)
    assert store.step(run)
    assert not store.step(run)
    assert db.one("SELECT samples FROM quote_recordings")["samples"] == 96000
    assert db.one("SELECT duplicates FROM tick_runs")["duplicates"] == 959 * len(carry)
    with db.transaction() as conn:
        row, _, state = store.read(conn, run)
    assert state["processed"] == 95900 and state["closed"] == 1
    assert state["status"] == "COMPLETE" and not state["positions"]
    assert state["cash"] == 999500
    worker = """import sys,json
sys.modules['MetaTrader5']=None
from research_backend.app import db,forward_store
db.initialize()
print(json.dumps(forward_store.audit(sys.argv[1])))
"""
    result = subprocess.run(
        [sys.executable, "-c", worker, run],
        cwd=Path(__file__).resolve().parents[1],
        env={
            **os.environ,
            "TRADEFORGE_STORAGE": str(tmp_path),
            "TRADEFORGE_DATA_DIR": str(profile),
        },
        text=True,
        capture_output=True,
        check=True,
    )
    proof = json.loads(result.stdout.splitlines()[-1])
    assert proof["chain"] == row["chain"] and proof["cash"] == state["cash"]
