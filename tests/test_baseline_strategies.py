"""P0-01 replay gates. All inputs are synthetic and local to a disposable profile."""
import json
import os
import subprocess
import sys
from pathlib import Path

from research_backend.app import (
    db, forward_routes, forward_store, strategy_midnight, strategy_midnight_runs,
    strategy_routes, tick_capture,
)
from research_backend.app.forward_engine import Request
from research_backend.app.markets import history, portfolio, validation
from research_backend.app.markets.contracts import Session
from research_backend.tests.test_forward import Tape
from scripts import forex_backup, midnight_strategy_fixture
from tradeforge.database import open_database


def seed(root, monkeypatch):
    monkeypatch.setitem(sys.modules, "MetaTrader5", None)
    open_database(root).dispose()
    quotes = root / "research" / "market" / "synthetic-midnight"
    manifest = midnight_strategy_fixture.write_fixture(quotes)
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_QUOTES", str(quotes))
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST", str(manifest))
    monkeypatch.delenv("TRADEFORGE_MIDNIGHT_CALENDARS", raising=False)
    monkeypatch.setattr(db, "DATABASE", root / "research" / "tradeforge.sqlite3")
    db.initialize()

    gap = strategy_routes.create_version(strategy_routes.validated(forward_routes.template()))
    tape = Tape()
    monkeypatch.setattr(tick_capture, "time_ns", lambda: tape.now * 1_000_000)
    monkeypatch.setattr(forward_store, "now", lambda: tape.now)
    tape.start()
    account = forward_store.create(Request(**tape.config(versions=[gap["version_id"]])))["id"]
    tape.run(account)
    assert forward_store.step(account)

    strict = strategy_routes.create_version(strategy_routes.validated(strategy_midnight.midnight_template()))
    run = strategy_midnight_runs.historical_run(
        strict["strategy_id"],
        strategy_midnight_runs.SessionInput(version=1, day=midnight_strategy_fixture.DAY, symbol="GBPUSD"),
    )
    assert run["input_kind"] == "fixture"

    session = Session(venue="NSE", symbol="TEST", day="2025-02-03")
    start, end = [int(t.timestamp() * 1000) for t in session.bounds]
    bars = [[t, 10000, 10005, 9995, 10000, 100] for t in range(start, end, 60000)]
    bars[35][2] = bars[35][4] = 10050
    bars[36][1:5] = [10050, 10200, 10050, 10200]
    history.publish(session, "TEST", "TRADE", "synthetic", bars, end)
    rules = portfolio.Rules(capital=100000, risk=50, daily_loss=150, stop=50,
                            reward=2, slots=3, slip=5, window=10, volume_pct=100)
    validation.save(validation.Save(venue="NSE", name="Synthetic range", expected=0, rules=rules))


def replay():
    """Independently replay each engine from persisted inputs, without launching the API."""
    versions = strategy_routes.strategy_list(limit=10, offset=0)
    account = db.one("SELECT id FROM forward_runs")["id"]
    audit = forward_store.audit(account)
    events = [json.loads(row["payload"]) for row in db.rows(
        "SELECT payload FROM forward_events WHERE run=? ORDER BY seq", (account,)
    )]
    run = json.loads(db.one("SELECT payload FROM strategy_midnight_runs")["payload"])
    frame = strategy_midnight_runs.replay(run["strategy_id"], run["run_id"], at=1780899120)
    case = next(c for c in frame["cases"] if c["id"] == "46784a119dd5b99fd057")

    rule, = validation.library("NSE")
    source = db.one("SELECT id FROM market_hours")["id"]
    request = portfolio.Run(rule_id=rule["id"], ids=[source], rules=rule["rules"])
    cash = portfolio.simulate(request, *portfolio.load_sessions(request))
    return {
        "fingerprints": {str(v["schema_version"]): v["configuration_fingerprint"] for v in versions},
        "forward": audit,
        "triggers": [e["ms"] for e in events if e["kind"] == "DECISION"
                     and e["state"] == "TRIGGER_QUALIFIED"],
        "ticks": db.one("SELECT count(*) AS n FROM recorded_ticks")["n"],
        "strict": [frame["authority"], frame["input_kind"], case["decision"], case["plan"]],
        "cash_rule": rule["id"],
        "cash_day": cash["days"][0],
        "cash_summary": cash["periods"]["development"]["summary"],
    }


def test_clean_process_strategy_restore(tmp_path, monkeypatch):
    source = tmp_path / "source"
    seed(source, monkeypatch)
    expected = replay()
    # Pin semantics before checking source/restore parity. Generated order and version IDs
    # make the forward chain unique per account, so compare that hash across the restore.
    assert expected["fingerprints"] == {
        "2": "ecc09ebf447ceb256adc8d75b703dfe5e0e4adb08fe75b8a39d96cfbd6fde180",
        "3": "64c18d06b18badb3f8c159c025b1afe645c5602ad117a2389baba53e44a38247",
    }
    assert expected["ticks"] == 56
    assert expected["triggers"] == [1763039460000]
    assert expected["forward"]["events"] == 12
    assert expected["forward"]["cash"] == 989500  # USD cents
    authority, kind, decision, plan = expected["strict"]
    assert (authority, kind, decision) == ("HISTORICAL_SIMULATION", "fixture", 1780899120)
    assert (plan["entry"], plan["stop"], plan["target"]) == (133040, 133105, 132912)
    assert expected["cash_rule"] == "42458938d4b4ba5b291e2b7bb36014a666752a2b4c50204813f895fa7e4da8af"
    assert expected["cash_day"]["decisions"]["TEST"][-1] == [36, "SIGNAL", 1, []]
    assert expected["cash_day"]["balance"] == 10028590  # INR paise
    assert expected["cash_summary"]["fees"] == 3517

    backup = forex_backup.create(source, tmp_path / "backups")
    restored = forex_backup.restore(backup, tmp_path / "restored")
    # Do not leave any source inputs at their original paths during replay.
    source.rename(tmp_path / "offline")
    quotes = restored / "research" / "market" / "synthetic-midnight"
    child = subprocess.run(
        [sys.executable, "-B", "-c",
         "import sys,runpy,json; sys.modules['MetaTrader5']=None; "
         "print(json.dumps(runpy.run_path(sys.argv[1])['replay']()))", str(Path(__file__).resolve())],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "TRADEFORGE_STORAGE": str(restored),
             "TRADEFORGE_DATA_DIR": str(restored / "research"),
             "TRADEFORGE_MIDNIGHT_QUOTES": str(quotes),
             "TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST": str(quotes / "manifest.json")},
        text=True, capture_output=True, timeout=60,
    )
    assert child.returncode == 0, child.stderr
    assert json.loads(child.stdout) == expected
