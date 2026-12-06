"""Saved input identity through rotation, restart and provenance relabeling."""
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from research_backend.app import midnight_calendar as calendars
from scripts.midnight_strategy_fixture import write_fixture
from scripts.verify_midnight_operator import server
from scripts.verify_saved_midnight import API, ROOT, checked


def open_locator(client, url):
    key = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    return client.get(f"{API}/{key['strategy']}/midnight-runs/{key['strategy_run']}/replay",
                      params={"at": key["at"], "case": key["case"]})


def test_rotated_calendar_after_restart(tmp_path, monkeypatch):
    quotes = tmp_path / "quotes"
    manifest = write_fixture(quotes)
    archive = tmp_path / "calendars"
    archive.mkdir()
    default = archive / "ff-weekly.json"
    original = (calendars.BUNDLED / default.name).read_bytes()
    default.write_bytes(original)
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_CALENDARS", str(archive))
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST", str(manifest))
    query = dict(symbol="GBPUSD", version=1, day="2026-06-08")
    with server(ROOT, quotes, tmp_path) as client:
        template = next(t["definition"] for t in checked(client.get(API + "/templates")) if t["id"] == "midnight-fvg")
        saved = checked(client.post(API, json=template))
        strategy = f"{API}/{saved['strategy_id']}"
        route = strategy + "/midnight-runs"
        run = checked(client.post(route, json=query))
        case = next(c for c in run["cases"] if c["id"] == "46784a119dd5b99fd057")
        link = case["strategy_replay"]
        frame = checked(open_locator(client, link))
        draft = checked(client.get("/research/api/midnight-strategy-plan/draft",
                                   params=dict(case_id=case["id"], at=case["decision"], run_id=run["run_id"])))
        trade = checked(client.post("/research/api/trades", json=draft["plan"]))
        (archive / "00-unrelated.json").write_bytes(b'{"schema":0}')
        assert checked(open_locator(client, link)) == frame
    (archive / "01-malformed.json").write_bytes(b'{')
    retained = archive / "retained-A.json"
    default.rename(retained)
    default.write_text(json.dumps(json.loads(original) | {"taxonomy": "Calendar B"}), encoding="utf-8")
    with server(ROOT, quotes, tmp_path) as client:
        reopened = checked(client.get("/research/api/trades/" + trade["id"]))
        for url in (link, reopened["strategy_evidence"]["replay"]):
            response = open_locator(client, url)
            assert response.status_code == 200, response.text
            assert checked(response) == frame
        assert frame["run"]["calendar_sha256"] == calendars.sha(original)
        uncached = checked(client.post(route, json=query | {"day": "2026-06-09"}))
        assert uncached["input_pin"] == run["input_pin"]
        new_definition = {k: v for k, v in template.items() if k not in ("input_pin", "effective_configuration")}
        revised = checked(client.post(strategy + "/revisions", json=dict(expected_version=1, definition=new_definition)))
        current_run = checked(client.post(route, json=query | {"version": 2}))
        assert current_run["input_pin"] == revised["definition"]["input_pin"]
        assert current_run["input_pin"]["calendar_sha256"] == calendars.sha(default.read_bytes())
        retained.write_bytes(original + b"\n")
        changed = open_locator(client, link)
        assert changed.status_code == 409 and calendars.sha(original) in changed.json()["detail"]
        retained.unlink()
        unavailable = open_locator(client, link)
        assert unavailable.status_code == 409 and "pinned" in unavailable.json()["detail"].lower()
        assert checked(client.get(strategy, params={"version": 1}))["definition"]["input_pin"] == run["input_pin"]


@pytest.mark.parametrize("known", [True, False], ids=["synthetic-at-historical-path", "unrecognized-content"])
def test_manifest_content_controls_public_provenance(client, tmp_path, monkeypatch, known):
    manifest = write_fixture(tmp_path / "docs" / "midnight-fvg")
    if not known:
        manifest.write_bytes(manifest.read_bytes() + b"\n")
    # Pretend the configured bundled path also contains these bytes.
    monkeypatch.setattr(calendars, "QUOTE_MANIFEST", manifest)
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST", str(manifest))
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_QUOTES", str(manifest.parent))
    api = "/api/strategies/v1"
    template = next(t["definition"] for t in client.get(api + "/templates").json() if t["id"] == "midnight-fvg")
    saved = client.post(api, json=template).json()
    route = f"{api}/{saved['strategy_id']}/midnight-runs"
    query = dict(symbol="GBPUSD", version=1, day="2026-06-08")
    run = client.post(route, json=query).json()
    kind = "fixture" if known else "unrecognized"
    assert run["input_kind"] == kind
    relocated = tmp_path / "renamed.json"
    relocated.write_bytes(manifest.read_bytes())
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST", str(relocated))
    assert client.post(route, json=query).json() == run
    case = next(c for c in run["cases"] if c["id"] == "46784a119dd5b99fd057")
    ref = dict(at=case["decision"], case_id=case["id"], run_id=run["run_id"])
    replay = client.get(f"{route}/{run['run_id']}/replay", params=dict(case=case["id"], at=case["decision"])).json()
    draft = client.get("/api/midnight-strategy-plan/draft", params=ref).json()
    trade = client.post("/api/trades", json=draft["plan"]).json()
    assert replay["authority"] == "HISTORICAL_SIMULATION"
    assert replay["input_kind"] == trade["strategy_evidence"]["input_kind"] == kind


def test_old_path_derived_label_preserves_run_plan_and_url(client, tmp_path, monkeypatch):
    from research_backend.app import db, strategy_midnight_runs

    manifest = write_fixture(tmp_path / "market")
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST", str(manifest))
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_QUOTES", str(manifest.parent))
    api = "/api/strategies/v1"
    template = next(t["definition"] for t in client.get(api + "/templates").json() if t["id"] == "midnight-fvg")
    saved = checked(client.post(api, json=template))
    route = f"{api}/{saved['strategy_id']}/midnight-runs"
    query = dict(symbol="GBPUSD", version=1, day="2026-06-08")
    # Seed the immutable rows with the previous path-derived classification.
    with monkeypatch.context() as old:
        old.setattr(strategy_midnight_runs, "input_kind", lambda pin: "historical")
        legacy = checked(client.post(route, json=query))
        case = next(c for c in legacy["cases"] if c["id"] == "46784a119dd5b99fd057")
        params = dict(case_id=case["id"], at=case["decision"], run_id=legacy["run_id"])
        draft = checked(client.get("/api/midnight-strategy-plan/draft", params=params))
        trade = checked(client.post("/api/trades", json=draft["plan"]))
    verified = checked(client.post(route, json=query))
    assert verified == (legacy | {"recorded_input_kind": "historical", "input_kind": "fixture"})
    assert checked(client.get(route, params=dict(version=1)))[0]["run_id"] == legacy["run_id"]
    frame = checked(client.get(f"{route}/{legacy['run_id']}/replay",
                               params=dict(case=case["id"], at=case["decision"])))
    assert (frame["recorded_input_kind"], frame["input_kind"]) == ("historical", "fixture")
    assert frame["strategy_run_id"] == legacy["run_id"]
    fresh = checked(client.get("/api/midnight-strategy-plan/draft", params=params))
    assert fresh["strategy_evidence"]["input_kind"] == "fixture"
    assert fresh["strategy_evidence"]["quote_manifest_sha256"] == calendars.sha(manifest.read_bytes())
    reopened = checked(client.get("/api/trades/" + trade["id"]))
    assert reopened["strategy_evidence"] == draft["strategy_evidence"]
    assert reopened["verified_input_kind"] == "fixture"
    assert reopened["strategy_evidence"]["replay"] == case["strategy_replay"]
    with db.transaction() as conn:
        records = conn.execute("SELECT payload FROM strategy_midnight_runs").fetchall()
        assert [json.loads(row[0]) for row in records] == [legacy]


def test_calendar_selection_validates_only_authenticated_bytes(tmp_path, monkeypatch):
    from research_backend.app import strategy_midnight as saved

    original = (calendars.BUNDLED / "ff-weekly.json").read_bytes()
    original_sha = calendars.sha(original)
    default = tmp_path / "ff-weekly.json"
    wrong_schema = b'{"schema":0}'
    default.write_bytes(wrong_schema)
    (tmp_path / "00-noise.json").write_bytes(b"[")
    (tmp_path / "retained.json").write_bytes(original)
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_CALENDARS", str(tmp_path))

    # Schema validation still applies to a selected default and to matched archive bytes.
    with pytest.raises(ValueError, match="Unknown calendar schema"):
        saved.source_inputs("archived")
    with pytest.raises(ValueError, match="Pinned calendar .* invalid: Unknown calendar schema"):
        calendars.pinned_calendar(tmp_path, calendars.sha(wrong_schema))

    quote_hash = calendars.sha(saved.manifest_path().read_bytes())
    rule_hash = calendars.sha(calendars.RULES_PATH.read_bytes())
    good = calendars.inputs(quote_hash, rule_hash, calendars.load_calendar(tmp_path / "retained.json"))
    assert saved.source_inputs("archived", good)[1] == good
    with pytest.raises(ValueError, match="full input pin"):
        saved.source_inputs("archived", good | {"normalized_sha256": "0" * 64})
    assert calendars.resolve_run(good["id"], tmp_path)[0] == good  # Legacy ID-only caller.
    assert calendars.resolve_run(None, tmp_path) == (None, None)  # Original v1.
    absent = calendars.inputs(quote_hash, rule_hash, None)
    assert saved.source_inputs("absent", absent)[1:] == (absent, None)
    assert calendars.resolve_run(absent["id"], tmp_path) == (absent, None)
    assert original_sha == good["calendar_sha256"]
