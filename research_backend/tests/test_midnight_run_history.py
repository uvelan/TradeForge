"""Public keyset paging for immutable, version-bound saved sessions."""
from datetime import date, timedelta

from research_backend.app import strategy_midnight_runs
from research_backend.app.db import transaction
from scripts.midnight_strategy_fixture import write_fixture


API = "/api/strategies/v1"
TABLES = ("strategy_midnight_runs", "trades", "plan_versions", "journal_entries",
          "midnight_operator_decisions", "plan_paper_events")


def counts():
    with transaction() as db:
        return {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}


def test_run_history_pages_are_stable_bounded_and_read_only(client, tmp_path, monkeypatch):
    manifest = write_fixture(tmp_path / "quotes")
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST", str(manifest))
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_QUOTES", str(manifest.parent))
    template = next(t["definition"] for t in client.get(API + "/templates").json() if t["id"] == "midnight-fvg")
    def create_strategy():
        result = client.post(API, json=template)
        result.raise_for_status()
        return API + "/" + result.json()["strategy_id"]

    strategy = create_strategy()
    other = create_strategy()
    route = strategy + "/midnight-runs"
    def page(limit=50, cursor=None, path=route, version=1):
        params = {"version": version, "paged": True, "limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        return client.get(path, params=params)

    def create(day, version=1):
        response = client.post(route, json={"day": str(day), "symbol": "GBPUSD", "version": version})
        response.raise_for_status()
        return response.json()

    assert client.get(route, params={"version": 1}).json() == []
    assert page().json() == {"items": [], "next_cursor": None}
    # Reproduce a population above the old ceiling with equal creation times to test the tie breaker.
    monkeypatch.setattr(strategy_midnight_runs, "utc_now", lambda: "2030-01-01T00:00:00.000Z")
    fixture = create("2026-06-08")
    ids = {fixture["run_id"]}
    days = [date(2025, 12, 1) + timedelta(days=i) for i in range(160)]
    days = [d for d in days if d.weekday() < 5]
    for day in days[:99]:
        ids.add(create(day)["run_id"])
    assert len(ids) == 100
    first = page().json()
    second = page(cursor=first["next_cursor"]).json()
    assert len(second["items"]) == 50 and second["next_cursor"] is None
    ids.add(create(days[99])["run_id"])
    assert len(ids) == 101
    legacy = client.get(route, params={"version": 1}).json()
    assert len(legacy) == 50 and isinstance(legacy, list)
    first = page().json()
    assert first["items"] == legacy
    assert len(client.get(route, params={"version": 1, "limit": 100}).json()) == 100

    new_version = client.post(strategy + "/revisions", json={"expected_version": 1,
                              "definition": template | {"name": "Second version"}})
    new_version.raise_for_status()
    create(days[0], version=2)
    cursor = first["next_cursor"]
    assert page(cursor=cursor, path=other + "/midnight-runs").status_code == 422
    assert page(cursor=cursor, version=2).status_code == 422
    for invalid in ("", "?", "x" * 65, "0" * 64):
        assert page(cursor=invalid).status_code == 422
    assert page(limit=101).status_code == 422

    monkeypatch.setattr(strategy_midnight_runs, "utc_now", lambda: "2030-01-01T00:00:01.000Z")
    inserted = create(days[100])["run_id"]
    before = counts()
    assembled = list(first["items"])
    for size in (50, 1):
        more = page(cursor=cursor).json()
        assert len(more["items"]) == size
        assembled.extend(more["items"])
        cursor = more["next_cursor"]
    assert cursor is None
    assert [item["run_id"] for item in assembled] == sorted(ids)
    assert page().json()["items"][0]["run_id"] == inserted
    by_id = client.get(route + "/" + fixture["run_id"])
    assert by_id.json() == fixture
    case = next(c for c in fixture["cases"] if c["id"] == "46784a119dd5b99fd057")
    frame = client.get(route + "/" + fixture["run_id"] + "/replay",
                       params={"at": case["decision"], "case": case["id"]})
    assert frame.json()["strategy_run_id"] == fixture["run_id"]
    assert counts() == before
