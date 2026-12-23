from datetime import date

import numpy as np
import pytest

from research_backend.app.midnight_live import LiveSession
from research_backend.app.midnight_market import stamp
from research_backend.app.midnight_versions import external_rules
from research_backend.app.strategy_midnight import RULES
from scripts.midnight_backtest import evaluate

DAY = date(2026, 6, 8)
START = stamp(DAY)


def late_case(index, breach=False, through=100, legacy=False):
    ticks = []
    for i in range(101):
        high = 1100 if i == 7 else 1020
        if i == index:
            high = 1030
        if breach and i == index+1:
            high = 1031
        low = 960 if i == 32 else 980
        close = 1010-i//20
        for sec in range(0,180,3):
            price = (1000, high, low, close)[sec//45]
            ticks.append(((START+i*180+sec)*1000,price,price+2))
    market = LiveSession(DAY,np.array(ticks),None)
    cal = {"coverage":[dict(currency=s, start=START, end=START+86400, published=START)
                       for s in ("GBP","USD")], "events":[]}
    rules = external_rules(RULES,legacy=True) if legacy else external_rules(RULES)
    _, cases = evaluate(market,"GBPUSD",DAY,"test",rules,"external",START+through*180,cal)
    return next(c for c in cases if c["arm"] == START+(index+1)*180 and c["branch"]=="short")


def test_late_sweep_cannot_complete_a_full_m15_plus_m3():
    result = late_case(90,breach=True)  # 04:33 close
    assert result["first_blocker"] == "INSUFFICIENT_SESSION_TIME"
    assert [e["state"] for e in result["events"]] == ["rejected"]
    assert late_case(90,breach=True,legacy=True)["first_blocker"] == "SWEEP_EXTREME_BREACHED"


def test_last_feasible_sweep_keeps_single_point_breach_rule():
    assert late_case(89,breach=True)["first_blocker"] == "SWEEP_EXTREME_BREACHED"
    assert late_case(89,through=94)["events"][-1]["state"] == "swept"
    closed = late_case(89,through=95)
    assert closed["events"][-1] == {"state":"expired","at":START+95*180,"reason":"NO_15M_REACTION"}
    assert closed["events"] == late_case(89)["events"]


def test_legacy_pin_and_wick_evidence():
    from research_backend.app import midnight_calendar
    from research_backend.app.strategy_midnight import rules_for, source_inputs
    old, _ = next(midnight_calendar.registered_runs(midnight_calendar.BUNDLED,
                                                    variant="external", rollover=True, legacy=True))
    assert source_inputs("absent",old,"external")[1] == old
    assert rules_for("external",old)["rule_version"] == "midnight-external-3"
    assert rules_for("external")["rule_version"] == "midnight-external-3.1"
    breach = late_case(89, breach=True)["breach"]
    assert breach["points"] == 1 and not breach["closed_beyond"]
    assert "breach" not in late_case(89, breach=True, through=90)


def test_old_weekly_csv_accepts_exact_schema_only():
    from scripts.midnight_calendar_normalize import parse
    header = b"Title,Country,Date,Time,Impact,Forecast,Previous"
    row = b"Release,GBP,03-04-2024,6:00am,High,,"
    assert parse(header+b"\n"+row, "csv")[0][3].hour == 6
    with pytest.raises(ValueError):
        parse(header+b",URL\n"+row, "csv")
    with pytest.raises(ValueError):
        parse(header.replace(b"Time",b"Other")+b"\n"+row,"csv")


def test_comparison_replay_is_bound_to_dates_and_sources(client, tmp_path, monkeypatch):
    from research_backend.app import midnight_history
    from scripts.midnight_compare import compare
    from scripts.midnight_strategy_fixture import write_fixture
    import json
    # Copy only the replay archive. The API fixture's SQLite WAL and shared
    # memory files in tmp_path may disappear as connections close.
    archive = tmp_path / "history"
    archive.mkdir()
    manifest = write_fixture(archive)
    doc = json.loads(manifest.read_bytes())
    doc["partitions"].append(dict(symbol="AUDUSD",day=str(DAY),error="missing"))
    manifest.write_text(json.dumps(doc))
    schedule = archive/"calendar.json"
    schedule.write_text(json.dumps(dict(schema=1,taxonomy="empty test",events=[],sources=[],coverage=[])))
    monkeypatch.setattr(midnight_history, "HISTORY", archive)
    compare(archive,archive/"comparison",DAY,DAY)
    opts = [o for o in client.get("/api/midnight/runs").json() if o.get("window")]
    assert {o["variant"] for o in opts} == {"strict", "sequential", "external", "context"}
    pin=next(o["id"] for o in opts if o["variant"]=="external")
    path="/api/midnight/GBPUSD/2026-06-08/external"
    assert client.get(path,params={"run":pin}).status_code==200
    assert client.get(path.replace("external","strict"),params={"run":pin}).status_code==409
    assert client.get(path.replace("06-08","06-09"),params={"run":pin}).status_code==422
    # Changing only the archive's manifest bytes must produce a separate pin.
    import shutil
    extra = archive / "independent"
    shutil.copytree(archive, extra, ignore=shutil.ignore_patterns("comparison", "independent"))
    (extra / "manifest.json").write_bytes(manifest.read_bytes() + b" ")
    compare(extra, extra / "comparison-v4", DAY, DAY)
    opts = [o for o in client.get("/api/midnight/runs").json() if o.get("window")]
    assert len(opts) == 8
    second = next(o["id"] for o in opts if o["variant"] == "external" and o["id"] != pin)
    assert client.get(path, params={"run": second}).status_code == 200
    schedule.write_bytes(schedule.read_bytes()+b" ")
    assert client.get(path,params={"run":pin}).status_code==409
    assert client.get(path, params={"run": second}).status_code == 200
    (extra / "manifest.json").write_bytes(manifest.read_bytes())
    assert client.get(path, params={"run": second}).status_code == 409
