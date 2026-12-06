"""Public saved-strategy and cutoff contracts. The qualification case uses generated quote inputs."""
from copy import deepcopy
from pathlib import Path
import json
import sqlite3

import pytest

from research_backend.app.db import transaction
from research_backend.app.strategy_midnight_runs import resolve_strategy_case
from scripts.midnight_strategy_fixture import write_fixture


API = "/api/strategies/v1"


def test_legacy_definitions_and_fingerprints(client):
    snapshots = Path(__file__).resolve().parents[2] / "docs/midnight-saved-strategy/legacy-fingerprints.json"
    for record in json.loads(snapshots.read_bytes()):
        r = client.post(API + "/validate", json=record["definition"]).json()
        assert r["valid"]
        assert (r["configuration_fingerprint"], r["definition"]) == (record["configuration_fingerprint"],record["definition"])


def test_frozen_capability_and_variant_isolation(client, tmp_path, monkeypatch):
    manifest = write_fixture(tmp_path / "market-fixture")
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST", str(manifest))
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_QUOTES", str(manifest.parent))
    d = next(x["definition"] for x in client.get(API + "/templates").json() if x["id"] == "midnight-fvg")
    assert (d["variant"], d["timeframes"]) == ("strict", {"trigger":"M3", "context":"M15", "bias":"H1"})
    assert d["input_pin"]["calendar_sha256"]
    for key, wrong in (("availability_modes", ["STRICT_RECORDED"]), ("timeframes", {"context":"M5"}),
                       ("effective_configuration", {"end_hour":6}), ("input_pin", {})):
        assert not client.post(API + "/validate", json=d | {key:wrong}).json()["valid"]
    saved = client.post(API,json=d).json()
    path = API + "/" + saved["strategy_id"]
    route = path + "/midnight-runs"
    request = dict(version=1,symbol="GBPUSD",day="2026-06-08")
    before = {}
    with transaction() as db:
        for table in ("trades","plan_versions","journal_entries","midnight_operator_decisions","plan_paper_events"):
            before[table] = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    run = client.post(route,json=request).json()
    assert run["authority"] == "HISTORICAL_SIMULATION" and run["input_kind"] == "fixture"
    assert client.post(route,json=request).json() == run
    assert client.get(route,params={"version":1}).json()[0]["run_id"] == run["run_id"]
    read = route + "/" + run["run_id"]
    assert client.get(read).json() == run
    target = next(c for c in run["cases"] if c["id"] == "46784a119dd5b99fd057")
    assert target["decision"] == 1780899120
    assert target["process_grade"] == "PASS"
    assert resolve_strategy_case(run["run_id"],target["id"],target["decision"])["case"]["plan"] == target["plan"]
    for at in (target["arm"] - 1, target["decision"] - 1, target["decision"]):
        frame = client.get(read + "/replay",params={"at":at,"case":target["id"]}).json()
        assert frame["cutoff"] == at
        assert all(b["available_at"] <= at for b in frame["candles"])
        c = next((x for x in frame["cases"] if x["id"] == target["id"]),None)
        if at < target["arm"]:
            assert c is None
        elif at < target["decision"]:
            assert "plan" not in c
        else:
            assert c["events"][-1]["state"] == "qualified"
    assert client.get(read + "/replay",params={"at":target["decision"],"case":"deadbeef"}).status_code == 404
    for v, (variant,mode) in enumerate((("strict","absent"),("baseline","archived")),2):
        revision = deepcopy(d)
        revision.pop("effective_configuration")
        revision.pop("input_pin")
        revision.update(variant=variant,calendar_mode=mode)
        res = client.post(path + "/revisions",json={"expected_version":v-1,"definition":revision}).json()
        assert res["version"] == v and res["configuration_fingerprint"] != saved["configuration_fingerprint"]
        revised = client.post(route,json=request | {"version":v}).json()
        assert revised["run_id"] != run["run_id"] and revised["variant"] == variant
        if mode == "absent":
            assert revised["input_pin"]["calendar_sha256"] is None
            assert all(c["first_blocker"] == "UNKNOWN_CALENDAR" for c in revised["cases"])
        else:
            assert revised["effective_configuration"]["variant_settings"]["target"] == "fixed_2R"
    assert client.get(path,params={"version":1}).json()["definition"] == d
    assert client.get(read).json() == run
    with transaction() as db:
        for table, count in before.items():
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == count
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE strategy_midnight_runs SET id=id WHERE id=?",(run["run_id"],))


def test_inspection_opens_when_a_later_blocker_is_known():
    from research_backend.app.strategy_midnight_runs import bind_cases

    run = dict(strategy_id="ST-test", run_id="saved", version=1, input_pin={"id": "inputs"},
               symbol="AUDUSD", day="2026-01-16", variant="strict")
    armed = {"at": 1768549500, "state": "armed"}
    invalidated = {"at": 1768549680, "state": "invalidated", "reason": "ARM_EXTREME_BREACHED"}
    case = dict(id="8afa11a2c642de6501f7", arm=armed["at"], events=[armed])
    bind_cases([case], run)
    assert case["inspect_at"] == armed["at"]
    case.update(first_blocker=invalidated["reason"], events=[armed, invalidated])
    bind_cases([case], run)
    assert case["inspect_at"] == invalidated["at"]
    assert "&at=1768549680&" in case["strategy_replay"]
