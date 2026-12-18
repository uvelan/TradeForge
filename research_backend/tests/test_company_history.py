"""Causal company evidence tests. Only disposable stores and inline synthetic rows."""
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from research_backend.app import db
from research_backend.app.markets import company_history as history, providers, routes, store

ROOT = "/api/markets/company-history"
NOW = int(datetime(2026, 2, 3, 10, tzinfo=UTC).timestamp() * 1000)
ISSUER = "DEMO001"
ISIN = "INE000A01001"
SECOND = "INE000A01002"
SOURCE = dict(source="https://example.org/listing", published="2025-01-01T09:00:00+05:30")
LISTING = dict(SOURCE, kind="LISTING", key="nse-1", venue="NSE", symbol="TEST", isin=ISIN, start="2025-01-01")
MEMBER = dict(SOURCE, kind="MEMBERSHIP", key="idx", index="NIFTY 500", venue="NSE", isin=ISIN, start="2025-01-01")
FILING = dict(SOURCE, kind="FILING", key="FY25", published="2025-05-01T12:00:00+05:30",
              period="2025-03-31", frequency="ANNUAL", scope="CONSOLIDATED", currency="INR",
              unit="PAISE", values=dict(revenue=120000, net_income=42000, debt=None))
ACTION = dict(SOURCE, kind="ACTION", key="div", isin=ISIN, action="DIVIDEND", cash_paise=125,
              ex_date="2025-06-03", record_date="2025-06-04", payment_date="2025-06-10")


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(db, "DATABASE", tmp_path / "test.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
    for attr in ("env", "client", "read"):
        monkeypatch.setattr(providers, attr, lambda *args: pytest.fail("Unexpected provider access"))
    monkeypatch.setattr(providers, "now", lambda: NOW)
    app = FastAPI()
    app.include_router(routes.router)
    origin = "http://127.0.0.1:4180"
    with TestClient(app, base_url=origin, client=("127.0.0.1", 1000), headers={"Origin": origin}) as http:
        yield http
    for table in ("market_ticket", "market_ticket_event", "market_capture", "desk_forward",
                  "market_quote", "paper_audit", "desk_fact"):
        assert db.rows(f"SELECT * FROM {table}") == []


def submit(api, *rows, issuer=ISSUER, status=200):
    response = api.post(ROOT + "/import", json=dict(issuer_id=issuer, permitted=True, records=rows))
    assert response.status_code == status, response.text
    if status == 200:
        receipt = response.json()
        assert receipt["issuer_id"] == issuer and receipt["order_authority"] is False
        return receipt


def view(api, issuer=ISSUER, **params):
    response = api.get(ROOT, params=dict(issuer_id=issuer, **params))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["order_authority"] is False and result["evidence"] == "LOCAL_RESEARCH"
    return result


def test_publication_and_receipt_are_both_required_before_an_amendment(api, monkeypatch):
    submit(api, LISTING)
    first = submit(api, FILING)
    assert submit(api, FILING)["added"] == 0
    assert "NO_ACTIVE_LISTING" not in view(api)["gaps"]
    assert view(api, at_ms=NOW - 1)["records"] == []
    before = view(api)
    patch = dict(FILING, replaces=first["ids"][0], published="2025-06-01T09:00:00Z",
                 values={"revenue": 115000, "net_income": -500})
    monkeypatch.setattr(providers, "now", lambda: NOW + 1000)
    after = submit(api, patch)
    assert submit(api, patch)["ids"] == after["ids"]
    assert view(api, at_ms=NOW) == before
    assert view(api, at_ms=NOW + 999)["records"][1]["values"]["debt"] is None
    assert view(api, at_ms=NOW + 1000)["records"][1]["values"]["revenue"] == 115000
    for cutoff, ids in [(NOW, first["ids"]), (NOW + 1000, first["ids"] + after["ids"])]:
        chain = api.get(ROOT + "/revisions", params=dict(issuer_id=ISSUER, key="FY25", at_ms=cutoff)).json()
        assert [r["id"] for r in chain["records"]] == ids
        assert [r["active"] for r in chain["records"]] == [False] * (len(ids)-1) + [True]
    submit(api, FILING, status=409)
    submit(api, dict(patch, values={"revenue": 1}), status=409)
    submit(api, dict(patch, replaces=after["ids"][0], scope="STANDALONE"), status=409)
    submit(api, dict(FILING, replaces=after["ids"][0]), status=409)
    submit(api, dict(FILING, key="dup"), status=409)
    monkeypatch.setattr(providers, "now", lambda: NOW)
    submit(api, LISTING, status=409)


def test_civil_day_membership_delisting_and_venue_identity(api):
    bse = dict(LISTING, key="bse", venue="BSE")
    sector = dict(SOURCE, key="s1", kind="SECTOR", sector="Technology", start="2025-01-01")
    receipt = submit(api, LISTING, bse, MEMBER, sector, FILING)
    assert not view(api)["gaps"]
    ended = dict(LISTING, end="2025-08-01", end_reason="DELISTED", replaces=receipt["ids"][0])
    submit(api, ended, status=409)  # Existing membership would outlive its listing.
    submit(api, ended, dict(MEMBER, end=ended["end"], replaces=receipt["ids"][2]))
    assert not view(api, day="2025-07-31")["gaps"]
    revised = view(api, day="2025-08-01")
    assert revised["gaps"] == ["MISSING_MEMBERSHIP"]
    assert {v["venue"] for v in revised["records"] if v["kind"] == "LISTING" and v["active"]} == {"BSE"}
    submit(api, dict(LISTING, isin=SECOND, start="2025-07-31"), issuer="DEMO002", status=409)
    submit(api, dict(LISTING, isin=SECOND, start="2025-08-01"), issuer="DEMO002")
    submit(api, dict(bse, symbol="REUSED"), issuer="DEMO003", status=409)
    assert "NO_ACTIVE_LISTING" in view(api, issuer="DEMO002", day="2025-07-31")["gaps"]
    assert view(api, issuer="DEMO002", day="2025-08-01")["records"][0]["active"]
    assert not db.rows("SELECT 1 FROM desk_report WHERE kind=?", (history.KIND + "DEMO003",))


def test_reopen_an_atomic_snapshot_when_corrections_tie_to_the_millisecond(api):
    empty = view(api)
    submit(api, FILING, status=409)
    first = submit(api, LISTING, FILING)
    saved = view(api)
    assert saved["cursor"] == first["ids"][-1]
    changed = dict(FILING, replaces=first["ids"][1], values={"revenue": 101})
    revised = submit(api, changed, MEMBER)
    assert revised["received_ms"] == saved["at_ms"] == empty["at_ms"]
    assert view(api)["cursor"] == revised["ids"][-1]
    for old in (empty, saved):
        assert view(api, cursor=old["cursor"], at_ms=old["at_ms"]) == old
    chain = api.get(ROOT + "/revisions", params=dict(issuer_id=ISSUER, key="FY25", at_ms=NOW,
                                                      cursor=saved["cursor"])).json()
    assert [r["id"] for r in chain["records"]] == [first["ids"][1]]
    assert chain["cursor"] == saved["cursor"]
    for params in (dict(cursor=first["ids"][0]), dict(cursor=revised["ids"][0]),
                   dict(cursor=saved["cursor"], at_ms=NOW-1), dict(cursor="f"*64)):
        assert api.get(ROOT, params=dict(issuer_id=ISSUER, **params)).status_code == 409
    assert api.get(ROOT, params=dict(issuer_id="DEMO002", cursor=saved["cursor"])).status_code == 409
    assert submit(api, changed, MEMBER)["added"] == 0


def test_symbol_change_membership_coverage_conflict_and_security_change(api):
    rename = dict(LISTING, end="2025-08-01", end_reason="SYMBOL_CHANGE")
    renamed = dict(LISTING, key="new", start=rename["end"], symbol="RENAME")
    submit(api, rename, renamed, MEMBER)
    assert not {"MISSING_MEMBERSHIP", "NO_ACTIVE_LISTING"} & set(view(api)["gaps"])
    submit(api, dict(MEMBER, key="dup", index="Nifty  500"), status=409)
    submit(api, dict(MEMBER, key="bse", venue="BSE"), status=409)
    submit(api, dict(renamed, key="clash", symbol="OTHER"), status=409)
    submit(api, dict(renamed, key="clash", isin=SECOND), status=409)
    submit(api, dict(LISTING, end="2025-09-01", end_reason="ISIN_CHANGE", isin=SECOND, symbol="SWAP"),
           dict(LISTING, key="swap2", start="2025-09-01", isin="INE000A01003", symbol="SWAP"),
           issuer="DEMO002")


def test_action_dates_distinct_same_day_events_and_repeated_import(api):
    split = dict(SOURCE, kind="ACTION", key="split", action="SPLIT", isin=ISIN,
                 ex_date="2025-06-03", old_units=1, new_units=2)
    bonus = dict(split, key="bonus", action="BONUS", new_units=1)
    rights = dict(split, key="rights", action="RIGHTS", price_paise=375)
    merger = dict(split, key="merger", action="MERGER", target_isin=SECOND, ex_date="2026-04-01")
    submit(api, ACTION, status=409)
    submit(api, LISTING, merger, status=409)
    terminal = dict(LISTING, end=merger["ex_date"], end_reason="MERGER")
    first = submit(api, terminal, ACTION, split, bonus, rights, merger)
    assert first["added"] == 6
    assert submit(api, ACTION, split, bonus, rights, merger)["added"] == 0
    submit(api, dict(merger, key="conflict", target_isin="INE000A01003", ex_date="2026-04-02"), status=409)
    submit(api, dict(ACTION, key="same"), status=409)
    submit(api, dict(ACTION, key="unknown", isin=SECOND), status=409)
    assert not any(r["active"] for r in view(api, day="2025-06-02")["records"] if r["kind"] == "ACTION")
    actions = {v["action"]: v for v in view(api, day="2025-06-03")["records"] if v["kind"] == "ACTION"}
    assert {k for k, v in actions.items() if v["active"]} == {"SPLIT", "BONUS", "RIGHTS", "DIVIDEND"}
    dividend = actions["DIVIDEND"]
    assert dividend["payment_date"] == "2025-06-10" and dividend["cash_paise"] == 125
    assert "MISSING_RECORD_DATE" in view(api)["gaps"]
    submit(api, dict(ACTION, cash_paise=150, replaces=dividend["id"]))
    assert len(history.revisions(ISSUER, "div")["records"]) == 2


def test_explicit_register_link_and_missing_owner_rollback(api):
    original = dict(venue="NSE", symbol="TEST", isin=ISIN, start="2025-01-01", source=SOURCE["source"])
    receipt = api.post("/api/markets/archive/register", json={"listings": [original]}).json()
    item = dict(LISTING, listings_id=receipt["id"])
    submit(api, dict(item, isin=SECOND), status=409)
    submit(api, item, dict(MEMBER, isin=SECOND), status=409)
    assert not db.rows("SELECT id FROM desk_report WHERE kind<>?", ("LISTINGS",))
    submit(api, item)
    assert view(api)["records"][0]["listings_id"] == receipt["id"]


def test_untrusted_legacy_register_source_cannot_bypass_link_validation(api):
    listing = dict(venue="NSE", symbol="TEST", isin=ISIN, start="2025-01-01",
                   source="https://example.org/file?key=PRIVATE")
    receipt = api.post("/api/markets/archive/register", json={"listings": [listing]}).json()
    response = api.post(ROOT + "/import", json=dict(
        issuer_id=ISSUER, permitted=True, records=[dict(LISTING, listings_id=receipt["id"])]))
    assert response.status_code == 409 and "PRIVATE" not in response.text
    assert view(api)["records"] == []


def test_ist_rollover_and_known_day_of_announced_change(api, monkeypatch):
    # 18:30 UTC is the next day in India.
    tick = int(datetime(2026, 2, 3, 18, 30, tzinfo=UTC).timestamp() * 1000)
    submit(api, dict(LISTING, end="2026-02-04", end_reason="DELISTED"), ACTION)
    monkeypatch.setattr(providers, "now", lambda: tick)
    earlier = view(api, at_ms=tick-1)
    assert earlier["day"] == "2026-02-03" and earlier["records"][0]["active"]
    assert view(api, at_ms=tick)["day"] == "2026-02-04"
    assert "NO_ACTIVE_LISTING" in view(api, at_ms=tick)["gaps"]


def test_conflicting_sectors_and_rejected_late_row_rollback(api):
    sector = dict(SOURCE, kind="SECTOR", sector="Technology", key="sector", start="2025-01-01")
    submit(api, LISTING, sector)
    before = view(api)
    submit(api, FILING, dict(sector, key="new", sector="Automotive"), status=409)
    assert view(api) == before


@pytest.mark.parametrize("row", [
    dict(FILING, values={"debt": None}), dict(FILING, unit="RUPEES"),
    dict(FILING, values={"cash": True}), dict(FILING, values={"equity": 1.5}),
    dict(FILING, published="2025-01-01T08:00:00Z"), dict(FILING, published="2025-05-10"),
    dict(FILING, published="2027-01-01T10:00:00Z"), dict(FILING, published="2025-05-01T12:00:00+05:90"),
    dict(ACTION, old_units=1), dict(ACTION, cash_paise=0), dict(ACTION, record_date="2025-06-01"),
    dict(ACTION, payment_date="2025-06-03"), dict(LISTING, end="2025-02-01"),
    dict(LISTING, start="2025-02-29"), dict(MEMBER, start="2025-06-01", end="2025-06-01"),
])
def test_reject_invalid_terms_before_any_write(api, row):
    submit(api, row, status=422)
    assert not db.rows("SELECT id FROM desk_report")


@pytest.mark.parametrize("source", [
    "http://example.org/PRIVATE", "https://PRIVATE@example.org/path", "https://example.org/?token=PRIVATE",
    "https://example.org/#PRIVATE", "https://example.org/%3FPRIVATE", "https://example.org\\PRIVATE",
    "https://127.0.0.1/PRIVATE", "https://localhost/PRIVATE", "https://example.org/\nPRIVATE",
    "https://example.org/token/PRIVATE",
])
def test_references_are_not_fetched_or_echoed(api, source):
    response = api.post(ROOT + "/import", json=dict(
        issuer_id=ISSUER, permitted=True, records=[dict(LISTING, source=source)]))
    assert response.status_code == 422 and "PRIVATE" not in response.text
    assert view(api)["gaps"][0] == "UNKNOWN_ISSUER"


def test_boundaries_permission_and_atomic_limit(api, monkeypatch):
    payload = dict(issuer_id=ISSUER, records=[LISTING])
    for extra in ({}, {"permitted": False}, {"permitted": 1}, {"permitted": True, "token": "PRIVATE"}):
        response = api.post(ROOT + "/import", json=payload | extra)
        assert response.status_code == 422 and "PRIVATE" not in response.text
    response = api.post(ROOT + "/import", json=payload | dict(permitted=True), headers={"Origin": "https://example.org"})
    assert response.status_code == 403
    monkeypatch.setattr(history, "LIMIT", 1)
    submit(api, LISTING, MEMBER, status=409)
    assert not db.rows("SELECT id FROM desk_report")
    for extra in (dict(at_ms=NOW+1), dict(day="2029-01-01"), dict(day="2026-02-31")):
        assert api.get(ROOT, params={"issuer_id": ISSUER, **extra}).status_code == 422
    assert api.get(ROOT + "/revisions", params=dict(issuer_id=ISSUER, key="div")).status_code == 404
