"""Synthetic registry, calendar and quote declarations on an isolated research store."""
from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from research_backend.app import db
from research_backend.app.markets import calendar, providers, routes, store

ROOT = "/api/markets/instruments"
DAY = "2026-02-02"
NOW = int(datetime(2026, 2, 2, 5, tzinfo=UTC).timestamp() * 1000)
PAIRS = ["EURUSD", "GBPUSD", "AUDUSD", "NZDUSD"]
ISIN = "INE000A01001"


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "synthetic.db")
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
    for table in ("market_ticket", "market_ticket_event", "market_capture", "desk_forward", "market_quote"):
        assert db.rows(f"SELECT * FROM {table}") == []


def fx(pair="EURUSD", **changes):
    return dict(venue="FX", symbol=pair, provider="MT5", provider_symbol=pair + ".demo",
                tick_size=1, lot_size=100000, quantity_step=1000, settlement="FX_SPOT",
                permitted_use="PAPER", order_types=["MARKET", "LIMIT"], publication_delay_ms=0,
                fx_schedule="NEW_YORK_17") | changes


def cash(venue="NSE", **changes):
    return dict(venue=venue, symbol="TEST", isin=ISIN, provider="UPSTOX", provider_symbol=venue+"_EQ|"+ISIN,
                tick_size=5, lot_size=1, quantity_step=1, settlement="CASH_T1",
                permitted_use="PAPER", order_types=["MARKET"], publication_delay_ms=0) | changes


def listing(api, **changes):
    rows = [dict(venue=venue, symbol="TEST", isin=ISIN, start=DAY, source="https://example.org/notice",
                 provider_id="12345") | changes for venue in ("NSE", "BSE")]
    response = api.post("/api/markets/archive/register", json={"listings": rows})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def save(api, items, day=DAY, **kwargs):
    response = api.post(ROOT + "/register", json=dict(day=day, instruments=items, **kwargs))
    assert response.status_code == 200, response.text
    return response.json()


def quote(row, at=NOW, **changes):
    return dict(identity=row["identity"], mapping_version=row["mapping_version"], provider=row["provider"],
                provider_symbol=row["provider_symbol"], transport="CONNECTED", observed_ms=at, received_ms=at,
                bid=10000, ask=10010) | changes


def preview(api, receipt, *quotes, at=NOW):
    response = api.post(ROOT + "/eligibility", json=dict(registry_id=receipt["id"], quotes=quotes, at_ms=at))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["order_authority"] is False and body["verified_observation"] is False
    assert body["evidence"] == "HYPOTHETICAL"
    return body["results"]


def test_four_pair_identity_cas_and_pinned_history(api):
    items = [fx(symbol) for symbol in PAIRS]
    items[-1].update(provider="OANDA_PRACTICE", provider_symbol="NZD_USD")
    assert api.get(ROOT, params=dict(day=DAY)).status_code == 404
    original = save(api, items)
    assert original["evidence"] == "OPERATOR_DECLARED" and original["order_authority"] is False
    assert original == save(api, items)
    rows = original["instruments"]
    assert len({v["identity"] for v in rows}) == 4
    assert all(v["scale"] == 100000 and v["currency"] == "USD" for v in rows)
    quotes = [quote(row) for row in rows]
    assert all(r["status"] == "PAPER_CANDIDATE" for r in preview(api, original, *quotes))
    items[0]["provider_symbol"] = "EURUSD.alt"
    stale = dict(day=DAY, instruments=items)
    assert api.post(ROOT + "/register", json=stale).status_code == 409
    second = save(api, items, expected_id=original["id"])
    assert save(api, items, expected_id=original["id"]) == second
    assert second["previous_id"] == original["id"]
    assert second["instruments"][0]["identity"] == rows[0]["identity"]
    assert preview(api, original, *quotes)[0]["reasons"] == ["REGISTRY_REPLACED"]
    assert preview(api, second, *quotes)[0]["reasons"] == ["MAPPING_CHANGED"]
    assert api.get(ROOT + "/" + original["id"]).json() == original
    assert api.get(ROOT, params=dict(day=DAY)).json() == second
    assert len(db.rows("SELECT id FROM desk_report")) == 2


def test_mixed_exchange_calendar_evidence_and_breaks(api):
    pin = listing(api)
    items = [cash(), cash("BSE", provider="KITE", provider_symbol="12345"), fx(), fx("GBPUSD")]
    receipt = save(api, items, listings_id=pin)
    nse, bse, *_ = receipt["instruments"]
    assert nse["identity"] != bse["identity"] and nse["issuer_id"] == bse["issuer_id"] == ISIN
    assert nse["calendar"]["session_id"] != bse["calendar"]["session_id"]
    assert nse["reasons"] == [] and bse["reasons"] == ["UNKNOWN_CALENDAR"]
    rule = calendar.Override(venue="BSE", day=DAY, closed=False, reference="synthetic calendar",
                             breaks=[["10:30", "10:35"]])
    calendar.save(rule)
    current = save(api, items, listings_id=pin, expected_id=receipt["id"])
    quotes = [quote(row) for row in current["instruments"]]
    quotes[-1]["transport"] = "OFFLINE"
    rows = preview(api, current, *quotes)
    assert [r["reasons"] for r in rows] == [[], ["OUTSIDE_SESSION"], [], ["TRANSPORT_UNAVAILABLE"]]
    assert api.get(ROOT + "/" + receipt["id"]).json() == receipt
    calendar.save(rule.model_copy(update=dict(closed=True)))
    assert "CALENDAR_CHANGED" in preview(api, current, *quotes)[1]["reasons"]
    closed = save(api, items, listings_id=pin, expected_id=current["id"])
    assert closed["instruments"][1]["reasons"] == ["CLOSED"]


def test_dated_listing_evidence_and_explicit_replacement(api):
    items = [cash(provider="KITE", provider_symbol="12345")]
    original = save(api, items)
    assert original["instruments"][0]["reasons"] == ["UNKNOWN_LISTING"]
    pin = listing(api, end="2026-02-03")
    change = dict(day=DAY, instruments=items, listings_id=pin, expected_id=original["id"])
    assert api.post(ROOT + "/register", json=change).status_code == 409
    assert api.post(ROOT + "/register", json=change | dict(confirm_listings=True)).json()["instruments"][0]["reasons"] == []
    assert save(api, items, day="2026-02-03", listings_id=pin)["instruments"][0]["reasons"] == ["UNKNOWN_LISTING"]
    assert api.get(ROOT + "/" + pin).status_code == 409


@pytest.mark.parametrize("change,reason", [
    ({"isin": "INE000A01002"}, "IDENTITY_MISMATCH"),
    ({"provider_id": "67890"}, "UNVERIFIED_MAPPING"),
    ({"source": "https://example.org/?password=not-for-display"}, "UNVERIFIED_MAPPING"),
])
def test_invalid_listing_sources_never_supply_identity(api, change, reason):
    pin = listing(api, **change)
    result = save(api, [cash(provider="KITE", provider_symbol="12345")], listings_id=pin)
    assert result["instruments"][0]["reasons"] == [reason]
    assert "not-for-display" not in str(result)


@pytest.mark.parametrize("items", [
    [fx()] * 2, [fx(pair) for pair in PAIRS + ["USDJPY"]], [fx(provider_symbol="GBPUSD")],
    [fx(provider_symbol="https://test.invalid/?a=key")], [fx(token="invalid")], [fx(quantity_step=0)],
    [cash(lot_size=2)], [cash(tick_size=0)], [cash(provider="MT5")], [cash(isin=None)],
    [cash(provider="KITE", provider_symbol="4294967296")], [cash(provider_symbol="BSE_EQ|"+ISIN)],
])
def test_invalid_registration_is_atomic(api, items):
    assert api.post(ROOT + "/register", json=dict(day=DAY, instruments=items)).status_code == 422
    assert db.rows("SELECT id FROM desk_report") == []


def test_validation_never_echoes_a_pasted_credential(api):
    secret = "https://example.org/?token=not-for-display"
    response = api.post(ROOT + "/register", json=dict(day=DAY, instruments=[fx(provider_symbol=secret)]))
    assert response.status_code == 422 and "not-for-display" not in response.text
    saved = save(api, [fx()])
    bad = quote(saved["instruments"][0], provider_symbol=secret)
    response = api.post(ROOT + "/eligibility", json=dict(registry_id=saved["id"], at_ms=NOW, quotes=[bad]))
    assert response.status_code == 422 and "not-for-display" not in response.text
    assert "not-for-display" not in db.one("SELECT payload FROM desk_report")["payload"]


def test_ordinary_session_does_not_establish_same_day_settlement(api):
    receipt = save(api, [cash(settlement="CASH_T0")], listings_id=listing(api))
    entry, = receipt["instruments"]
    assert entry["calendar"]["status"] == "OPEN"
    assert preview(api, receipt, quote(entry))[0]["reasons"] == ["UNVERIFIED_SETTLEMENT_SEGMENT"]


def test_replacing_one_member_requires_a_current_version(api):
    original = save(api, [fx()])
    saved = save(api, [fx(), fx("GBPUSD")], expected_id=original["id"])
    response = api.post(ROOT + "/register", json=dict(
        day=DAY, instruments=[fx(), fx("AUDUSD")], expected_id=original["id"]))
    assert response.status_code == 409 and "Registry changed" in response.text
    assert api.get(ROOT, params=dict(day=DAY)).json() == saved
    assert api.get(ROOT, params=dict(day="2026-02-31")).status_code == 422
    assert api.post(ROOT + "/register", json=dict(day=DAY, instruments=[fx()],
                    expected_id=saved["id"]), headers={"Origin": "https://example.org"}).status_code == 403


def test_adapter_lookup_uses_migrated_sequence_without_projecting_all_reports(api):
    """Exercise the actual PG query adapter against an offline cursor with migrated column names."""
    from unittest.mock import patch
    from tradeforge import pg_research
    from research_backend.app.markets import instrument_registry

    first = save(api, [fx()])
    second = save(api, [fx("GBPUSD")], expected_id=first["id"])
    save(api, [fx("NZDUSD")], day="2026-02-03")
    assert first["created_ms"] == second["created_ms"]
    with db.transaction() as conn:
        conn.execute("CREATE TEMP VIEW migrated AS SELECT id, kind, created, rowid AS _tf_rowid FROM desk_report")
        cursor = conn.cursor()

        def execute(sql, params):
            assert "_tf_rowid" in sql and "kind=%s" in sql
            cursor.execute(sql.replace("desk_report", "migrated").replace("%s", "?"), params)

        adapter = object.__new__(pg_research.Research)
        adapter.functions, adapter.pg = [], None
        with patch.object(pg_research.psycopg, "ClientCursor") as pg:
            pg.return_value.execute.side_effect = execute
            pg.return_value.fetchone.side_effect = cursor.fetchone
            assert instrument_registry.current_id(adapter, DAY) == second["id"]
            pg.assert_called_once()


def test_provider_schedule_dst_holiday_unknown_and_jpy(api):
    sunday = save(api, [fx()], day="2026-03-08")["instruments"][0]
    previous = save(api, [fx()], day="2026-03-01")["instruments"][0]
    for entry, hour in ((sunday, 21), (previous, 22)):
        opening, closing = entry["calendar"]["segments"][0]
        assert closing - opening == (24-hour)*3600000
    assert sunday["identity"] == previous["identity"]
    weekend = save(api, [fx()], day="2026-03-07")
    assert weekend["instruments"][0]["reasons"] == ["CLOSED"]
    holiday = save(api, [cash()], day="2026-01-26")
    assert "CLOSED" in holiday["instruments"][0]["reasons"]
    receipt = save(api, [fx("USDJPY"), fx(fx_schedule="UNKNOWN", settlement="UNKNOWN", order_types=[],
                                        permitted_use="RESEARCH", publication_delay_ms=None),
                         fx("GBPUSD", publication_delay_ms=1)])
    jpy, unknown, delayed = receipt["instruments"]
    assert jpy["scale"] == 1000 and jpy["reasons"] == ["UNSUPPORTED_PAIR"]
    assert set(unknown["reasons"]) == {"UNKNOWN_CALENDAR", "UNKNOWN_SETTLEMENT", "NO_ORDER_TYPES",
                                       "USE_NOT_PERMITTED", "UNKNOWN_DELAY"}
    assert delayed["reasons"] == ["DELAYED"]


def test_quote_time_mapping_price_and_independent_feed_gates(api, monkeypatch):
    result = save(api, [fx(tick_size=5)])
    entry, = result["instruments"]
    assert preview(api, result)[0]["reasons"] == ["NO_QUOTE"]
    for changes, reason in [
        (dict(observed_ms=NOW-1), "INVALID_CLOCK"), (dict(observed_ms=NOW+1), "INVALID_CLOCK"),
        (dict(received_ms=NOW+1), "INVALID_CLOCK"), (dict(transport="GAP"), "TRANSPORT_UNAVAILABLE"),
        (dict(bid=10015), "INVALID_BOOK"), (dict(bid=0), "INVALID_BOOK"), (dict(ask=10001), "OFF_TICK"),
        (dict(provider_symbol="GBPUSD"), "MAPPING_CHANGED"), (dict(provider="KITE"), "MAPPING_CHANGED"),
    ]:
        assert preview(api, result, quote(entry, **changes))[0]["reasons"] == [reason]
    request = dict(registry_id=result["id"], at_ms=NOW)
    assert api.post(ROOT + "/eligibility", json=request | dict(at_ms=NOW+1)).status_code == 422
    assert api.post(ROOT + "/eligibility", json=request | dict(quotes=[quote(entry)]*2)).status_code == 422
    assert api.post(ROOT + "/eligibility", json=request | dict(quotes=[quote(entry, identity="0"*64)])).status_code == 409
    assert "NOT_YET_REGISTERED" in preview(api, result, at=NOW-1)[0]["reasons"]
    monkeypatch.setattr(providers, "now", lambda: NOW+10001)
    assert preview(api, result, quote(entry), at=NOW+10000)[0]["age_ms"] == 10000
    assert preview(api, result, quote(entry), at=NOW+10001)[0]["reasons"] == ["STALE"]
    assert len(db.rows("SELECT id FROM desk_report")) == 1
