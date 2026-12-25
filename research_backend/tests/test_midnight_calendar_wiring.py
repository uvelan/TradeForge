"""Fixture-only point-in-time schedule proof through the production CLI and HTTP router."""
import json
import os
from datetime import date
from pathlib import Path
import subprocess
import sys

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from research_backend.app import midnight_calendar as calendar
from research_backend.app import midnight_routes as routes
from research_backend.app.midnight_execution import simulate
from research_backend.app.midnight_market import stamp

DAY = date(2026, 2, 17)
START = stamp(DAY)
SCAN = START + 40 * 180
DECISION = START + 43 * 180
ROOT = Path(__file__).resolve().parents[2]


def synthetic_inputs(directory):
    # Integer prices build the frozen strict-arm fixture from quotes (incl. elevated MSS volume).
    rows = []
    for i in range(43):
        o, h, l, c = (10000, 10008, 9990, 10005) if i < 30 else (
            (10018, 10030, 10012, 10025) if i < 35 else (10047, 10055, 10038, 10048))
        if i == 31:
            h = 10075
        if i == 36:
            h = 10065
        if i == 40:
            o, h, l, c = 10050, 10056, 9980, 10048
        if i == 41:
            o, h, l, c = 10049, 10135, 10048, 10130
        if i == 42:
            o, h, l, c = 10130, 10135, 10100, 10126
        for j in range(3):
            bids = ([o, h, l, c] if j == 0 else [c] * 4) + [c] * (96 if i == 41 else 6)
            for tick, bid in enumerate(bids):
                rows.append(((START + i * 180 + j * 60) * 1000 + tick, bid, bid + 2))
    rows.append((DECISION * 1000, 10126, 10128))
    p = directory / "fixture.parquet"
    pq.write_table(pa.table(dict(zip(("ms", "bid", "ask"), zip(*rows)))), p)
    manifest = {"feed": routes.RULES["feed"], "partitions": [
        dict(symbol="GBPUSD", day=str(DAY), file=p.name, rows=len(rows), sha256=calendar.sha(p.read_bytes())),
        dict(symbol="AUDUSD", day=str(DAY), error="fixture has no AUD quote tape")]}
    manifest_path = directory / "quotes.json"
    manifest_path.write_bytes(calendar.canonical(manifest))

    schedule = directory / "approved"
    schedule.mkdir()
    path = schedule / "calendar.json"
    source = dict(id="tape", url="https://example.invalid/fixture", sha256="a" * 64,
                  retrieved_utc="2026-12-02T00:00:00Z", timezone="UTC")
    periods = [dict(id=ccy + "-session", source="tape", currency=ccy, start=START, end=START+86400,
                    published=START-86400, complete=True) for ccy in ("GBP", "USD")]
    event = dict(id="release", currency="USD", source="tape", title="Artificial release", impact="high",
                 at=DECISION+1800, published=DECISION, status="scheduled")
    revisions = [event, {**event, "published": DECISION+1, "at": DECISION-1800+1},
                 {**event, "published": DECISION+2, "status": "cancelled"}]
    path.write_bytes(calendar.canonical(dict(schema=1, taxonomy="fixture only", sources=[source],
                                              coverage=periods, events=revisions)))
    return manifest_path, path


def run_cli(directory, manifest, path, name):
    out = directory / name
    args = [sys.executable, "-m", "scripts.midnight_backtest", "--manifest", str(manifest),
            "--data", str(directory), "--out", str(out), "--v2"]
    if path:
        args.extend(["--calendar", str(path)])
    subprocess.run(args, cwd=ROOT, check=True, capture_output=True, text=True)
    return out, json.loads((out/"receipt.json").read_bytes())["run"]


def jsonl(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def test_cli_and_http_calendar_wiring(client, tmp_path, monkeypatch):
    manifest, path = synthetic_inputs(tmp_path)
    monkeypatch.setattr(calendar, "QUOTE_MANIFEST", manifest)
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_CALENDARS", str(path.parent))
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_QUOTES", str(tmp_path))
    base = f"/api/midnight/GBPUSD/{DAY}/strict"
    collected = {}
    receipt = {"scope":"synthetic quote and calendar fixtures only", "cutoffs":[], "restarts":[]}
    saved = None
    for name, data in (("calendar", path), ("control", None)):
        out, pin = run_cli(tmp_path, manifest, data, name)
        collected[name] = pin["id"]
        assert pin["id"] in [r["id"] for r in client.get("/api/midnight/runs").json()]
        sessions = jsonl(out/"sessions.jsonl")
        cases = jsonl(out/"candidates.jsonl")
        strict = next(c for c in cases if c["arm"] == SCAN+180 and c["variant"] == "strict")
        assert strict["run_id"] == pin["id"] and strict["replay"].endswith("&run="+pin["id"])
        assert len([s for s in sessions if s["variant"] == "strict"]) == 522
        row = next(s for s in sessions if s["session"] == f"GBPUSD/{DAY}/strict")
        aud = next(s for s in sessions if s["session"] == f"AUDUSD/{DAY}/strict")
        def replay(cutoff):
            response = client.get(base, params={"at": cutoff, "run": pin["id"]})
            assert response.status_code == 200, response.text
            return response.json()
        for at, expected in [(SCAN, "PASS"), (DECISION, "NEWS_BLACKOUT"), (DECISION+1, "NEWS_BLACKOUT"),
                             (DECISION+2, "PASS"), (DECISION-1, "PASS")]:
            actual = replay(at)
            expected = expected if data else "UNKNOWN_CALENDAR"
            assert actual["calendar_status"]["status"] == expected
            assert next(s["status"] for s in row["calendar_windows"] if s["start"] <= at < s["end"]) == expected
            assert actual["run"] == pin
            receipt["cutoffs"].append({"run":name,"id":pin["id"],"cutoff":at,"status":expected,
                                      "covered":actual["calendar_status"]["covered"],
                                      "events":actual["calendar_status"]["events"]})
        end = replay(DECISION)
        case = next(c for c in end["cases"] if c["id"] == strict["id"])
        assert case["events"] == strict["events"]
        assert case["calendar_evidence"] == strict.get("calendar_decision", strict["calendar_scan"])
        if data:
            saved = client.post(base, params={"run":pin["id"]},
                                json={"case":strict["id"],"at":DECISION,"kind":"pass"}).json()
            assert saved["run"] == pin and saved["replay"] == strict["replay"]
            assert case["gates"]["calendar"] == "PASS"
            assert strict["events"][-1]["reason"] == "NEWS_BLACKOUT"
            assert strict["calendar_decision"]["events"][0]["at"] == DECISION+1800
            assert replay(DECISION+1)["calendar_status"]["events"][0]["at"] == DECISION+1-1800
            assert replay(DECISION+2)["calendar_status"]["superseded"][0]["status"] == "cancelled"
            assert aud["calendar_seconds"]["PASS"] == 0
            event = client.get(base.replace("GBPUSD", "AUDUSD"), params={"at":SCAN, "run":pin["id"]}).json()
            assert event["calendar_status"]["missing"] == ["AUD"]
            assert event["calendar_status"]["status"] == "UNKNOWN_CALENDAR"
        else:
            assert strict["events"][-1]["reason"] == "UNKNOWN_CALENDAR"
    assert collected["control"] != collected["calendar"]
    assert saved and "run=" in saved["replay"]
    assert "operator" not in client.get(base,params={"at":DECISION,"run":collected["control"]}).json()["cases"][0]
    # A new interpreter starts with the same on-disk journal and a new approved manifest.
    # Read the *persisted* link, independently resolve its original inputs, and count writes.
    other = json.loads(path.read_bytes())
    other["taxonomy"] = "second fixture release"
    (path.parent/"later.json").write_bytes(calendar.canonical(other))
    program = """
import json, sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from fastapi.testclient import TestClient
from research_backend.app import db, midnight_calendar
db.DATABASE = Path(sys.argv[1]) / "test.sqlite3"
midnight_calendar.QUOTE_MANIFEST = Path(sys.argv[1]) / "quotes.json"
from research_backend.app.main import app
with TestClient(app, base_url="http://127.0.0.1") as http:
    def counts():
        with db.transaction() as con:
            return [con.execute("SELECT count(*) FROM "+table).fetchone()[0]
                    for table in ("journal_entries","midnight_operator_decisions")]
    with db.transaction() as con:
        link = con.execute("SELECT payload FROM midnight_operator_decisions").fetchone()[0]
        link = json.loads(link)["replay"]
        assert con.execute("SELECT count(*) FROM journal_entries WHERE content=?",(link,)).fetchone()[0] == 1
    params = {k:v[0] for k,v in parse_qs(urlparse(link).query).items()}
    before = counts()
    response = http.get("/api/midnight/"+params.pop("midnight"),params=params)
    assert response.status_code == 200, response.text
    data = response.json()
    case = next(c for c in data["cases"] if c["id"] == params["case"])
    print(json.dumps(dict(run=data["run"]["id"],status=case["calendar_evidence"]["status"],
                          operator=case["operator"],before=before,after=counts())))
"""
    env = os.environ | {"TRADEFORGE_DATA_DIR":str(tmp_path/"restart")}
    with client.offline():
        proc = subprocess.run([sys.executable,"-c",program,str(tmp_path)],cwd=ROOT,env=env,
                              capture_output=True,text=True)
    assert proc.returncode == 0, proc.stderr
    reopened = json.loads(proc.stdout.splitlines()[-1])
    assert reopened["before"] == reopened["after"] == [1,1]
    assert reopened["operator"] == saved and reopened["run"] == collected["calendar"]
    assert reopened["status"] == "NEWS_BLACKOUT"
    receipt["restarts"].append(reopened)
    if dest := os.getenv("TRADEFORGE_CALENDAR_FIXTURE_RECEIPT"):
        Path(dest).write_bytes((json.dumps(receipt,sort_keys=True,indent=2)+"\n").encode())
    path.unlink()
    assert client.get(base, params={"at":DECISION, "run":collected["calendar"]}).status_code == 409
    for query in ({}, {"run": collected["control"]}):
        assert client.get(base, params={"at":DECISION, **query}).json()["calendar_status"]["status"] == "UNKNOWN_CALENDAR"


def test_between_quote_blackout_and_new_york_dst(tmp_path):
    _, path = synthetic_inputs(tmp_path)
    doc = json.loads(path.read_bytes())
    when = DECISION
    # Independently known release enters the inclusive window two seconds after activation.
    doc["events"] = [{**doc["events"][0], "at": when+1802, "published": START}]
    cal = calendar.Calendar(doc, calendar.sha(calendar.canonical(doc)))
    def order():
        return dict(id="case",branch="long",symbol="GBPUSD",decision=when,decision_quote={"ms":when*1000},
                    events=[dict(at=when,state="qualified")],plan=dict(entry=100,stop=90,target=120,risk=10))
    tape = np.array([[when*1000+10,102,103], [when*1000+2500,99,100]])
    case = order()
    simulate([case], tape, {}, when+60, when+3, routes.RULES, routes.RULES["variants"]["strict"], cal)
    assert case["events"][-1] == dict(at=when+2, ms=(when+2)*1000, state="unfilled", reason="NEWS_BLACKOUT")
    rewound = order()
    simulate([rewound], tape, {}, when+60, when+1, routes.RULES, routes.RULES["variants"]["strict"], cal)
    assert [e["state"] for e in rewound["events"]] == ["qualified", "order"]
    assert stamp(date(2026,3,9),2) - stamp(date(2026,3,6),2) == 71*3600
    assert stamp(date(2026,11,2),2) - stamp(date(2026,10,30),2) == 73*3600
