"""Synthetic archive proposals. No live provider or scheduled job."""
import asyncio
from datetime import UTC, datetime
import json

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from research_backend.app import db
from research_backend.app.historical_import import FEED
from research_backend.app.markets import acquisition, calendar, daily_history, daily_store, history, providers, sources
from research_backend.app.markets.contracts import Instrument, Session, canonical


DAY = "2025-02-03"
NEXT = "2025-02-04"
ASSET = dict(venue="NSE", symbol="TEST", isin="INE000A01001")
CASH = dict(kind="INDIA", assets=[ASSET], start=DAY, end=DAY)
FX = dict(kind="FX", start=DAY, end=DAY,
          fx=dict(symbol="EURUSD", start=DAY, end=DAY, first_hour=8, last_hour=12))
PREVIEW = "/archive/coverage"
QUEUE = PREVIEW + "/queue"


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "coverage.db")
    with db.transaction() as conn:
        db.initialize_sqlite(conn)
    monkeypatch.setattr(providers, "env", lambda name: "")
    monkeypatch.setattr(providers, "now", lambda: int(datetime(2025, 2, 5, tzinfo=UTC).timestamp() * 1000))
    monkeypatch.setattr(providers, "read", lambda *a, **k: pytest.fail("Unexpected provider request"))
    app = FastAPI()
    app.include_router(acquisition.router)
    with TestClient(app) as client:
        yield client


def preview(api, selection):
    response = api.post(PREVIEW, json=selection)
    assert response.status_code == 200, response.text
    return response.json()


def enqueue(api, selection, report, confirm=True):
    return api.post(QUEUE, json=dict(selection=selection, preview=report["preview"], confirm=confirm))


def pages():
    return [json.loads(row["payload"])[:2] for row in db.rows("SELECT payload FROM archive_page ORDER BY page")]


def minute(day=DAY, count=1, price=100, provider="UPSTOX", isin=ASSET["isin"]):
    spec = Session(venue="NSE", symbol="TEST", day=day)
    start, _ = spec.bounds
    first = int(start.timestamp()) * 1000
    bars = [[first + i*60000, price, price, price, price, 1] for i in range(count)]
    return history.publish(spec, provider, "TRADE", "NSE_EQ|" + isin, bars, first + count*60000)


def test_early_cutoff_and_gap_only_idempotent_queue(api, monkeypatch):
    first = minute()
    assert first["missing"] == 0
    minute(NEXT, 375)
    request = dict(CASH, end=NEXT)
    report = preview(api, request)
    assert report["counts"] == {"PARTIAL": 1, "COMPLETE": 1}
    assert report["queueable"] == 1 and not pages()
    row = report["rows"][0]
    assert row["first"] == row["last"] == DAY + "T09:15:00.000+05:30"
    assert row["missing"] == 374 and row["missing_unit"] == "minutes"
    assert row["publication_delay_ms"] is None
    assert enqueue(api, request, report, False).status_code == 422
    assert enqueue(api, request, report, 1).status_code == 422
    assert enqueue(api, request, report).status_code == 503
    assert not pages()
    monkeypatch.setattr(sources, "token", lambda: "fake")
    job = enqueue(api, request, report).json()["job"]
    assert enqueue(api, request, report).json()["job"] == job
    assert pages() == [["india", dict(ASSET, start=DAY, end=DAY, recover=False, registry_id=None)]]
    assert api.post(f"/archive/queue/{job}/cancel?venue=NSE").json()["counts"][0]["status"] == "CANCELLED"
    assert api.post(f"/archive/queue/{job}/resume?venue=NSE").json()["counts"][0]["status"] == "QUEUED"


def test_changed_evidence_and_identity_refuse_stale_queue(api):
    before = preview(api, CASH)
    minute(isin="INE000A01002")
    assert enqueue(api, CASH, before).status_code == 409
    assert preview(api, CASH)["rows"][0]["status"] == "IDENTITY_MISMATCH"
    minute()
    after = preview(api, CASH)
    assert after["counts"] == {"DISPUTED": 1}
    assert enqueue(api, CASH, after).status_code == 409
    assert not pages()


def test_calendar_and_registry_boundaries(api):
    bse = dict(CASH, assets=[dict(ASSET, venue="BSE")])
    assert preview(api, bse)["counts"] == {"UNKNOWN_CALENDAR": 1}
    special = calendar.Override(venue="NSE", day=DAY, closed=False, start="09:00", end="09:06",
                                breaks=[["09:02", "09:05"]], reference="synthetic session")
    calendar.save(special)
    report = preview(api, CASH)
    assert report["rows"][0]["missing"] == 3
    calendar.save(special.model_copy(update=dict(closed=True)))
    assert enqueue(api, CASH, report).status_code == 409
    assert preview(api, CASH)["counts"] == {"CLOSED": 1}
    listing = dict(ASSET, source="https://example.org/test", start=DAY, end=NEXT)
    pin = api.post("/archive/register", json={"listings": [listing]}).json()["id"]
    req = dict(CASH, end=NEXT, registry_id=pin)
    assert preview(api, req)["counts"] == {"CLOSED": 1, "IDENTITY_MISMATCH": 1}
    assert not pages()


def test_other_feeds_and_daily_references_do_not_fill_upstox(api):
    minute(count=375, provider="KITE_NSE")
    daily_store.save(Instrument(venue="NSE", symbol="TEST"), "HISTORY", "fixture",
                     dict(provider="test", basis="CLOSE", bars=[dict(date=DAY)]))
    report = preview(api, CASH)
    assert report["counts"] == {"MISSING": 1, "REFERENCE": 2}
    assert report["queueable"] == 1
    assert report["rows"][1]["provider"] == "KITE_NSE"
    assert report["rows"][2]["timeframe"] == "D1"
    assert all(row["isin"] is None and not row["queueable"] for row in report["rows"][1:])


def test_missing_days_split_around_complete_session_and_weekend(api, monkeypatch):
    monkeypatch.setattr(sources, "token", lambda: "fake")
    request = dict(CASH, start="2025-01-29", end=NEXT)
    minute("2025-01-30", count=375)
    report = preview(api, request)
    # Saturday's Budget session adjoins Friday. The Sunday closure still splits the pages.
    assert report["counts"] == {"MISSING": 5, "CLOSED": 1, "COMPLETE": 1}
    assert enqueue(api, request, report).status_code == 200
    assert [(p["start"], p["end"]) for _, p in pages()] == [
        ("2025-01-29", "2025-01-29"), ("2025-01-31", "2025-02-01"), (DAY, NEXT)]


@pytest.mark.parametrize("day,status,missing,notice", [
    ("2025-02-01", "MISSING", 375, "CMTR65729"),
    ("2025-10-21", "MISSING", 60, "CMTR70319"),
    ("2026-01-15", "CLOSED", None, "CMTR72260"),
    ("2026-02-01", "MISSING", 375, "CMTR72349"),
    ("2026-11-08", "MISSING", 70, "CMTR76941"),
    ("2022-10-24", "MISSING", 60, "CMTR54023"),
    ("2023-11-12", "MISSING", 60, "CMTR59124"),
    ("2024-11-01", "MISSING", 60, "CMTR64628"),
    ("2024-03-02", "MISSING", 105, "MSD60677"),
    ("2024-05-18", "MISSING", 105, "MSD61893"),
    ("2024-01-20", "MISSING", 375, "MSD60340"),
])
def test_dated_notice_overrides_weekly_default(api, monkeypatch, day, status, missing, notice):
    monkeypatch.setattr(providers, "now", lambda: int(datetime(2026, 12, 1, tzinfo=UTC).timestamp()*1000))
    selection = dict(CASH, start=day, end=day)
    result = preview(api, selection)
    assert result["counts"] == {status: 1}
    assert result["rows"][0]["missing"] == missing
    assert result["queueable"] == int(status == "MISSING")
    civil = datetime.fromisoformat(day).date()
    instrument = Instrument(venue="NSE", symbol="TEST")
    session = calendar.schedule("NSE", civil)
    assert (session.reference if session else None) == notice
    assert daily_history.gaps(instrument, civil, civil, []) == ([] if status == "CLOSED" else [day])
    assert daily_history.gaps(instrument, civil, civil, [{"date": day}]) == []
    if not result["queueable"]:
        assert enqueue(api, selection, result).status_code == 409
    bse = dict(selection, assets=[dict(ASSET, venue="BSE")])
    bse_result = preview(api, bse)
    if missing in (60, 70, 105) or day == "2024-01-20":
        assert bse_result["counts"] == {"MISSING": 1}
        assert bse_result["rows"][0]["missing"] == missing
        assert calendar.schedule("BSE", civil).reference.startswith("Upstox BSE")
        assert daily_history.gaps(Instrument(venue="BSE", symbol="TEST"), civil, civil, []) == [day]
        if missing == 105:
            for venue in ("BSE", "NSE"):
                assert calendar.schedule(venue, civil).breaks == [["10:00", "11:30"]]
    else:
        assert bse_result["counts"] == {"UNKNOWN_CALENDAR": 1}
    calendar.save(calendar.Override(venue="NSE", day=day, closed=False, start="10:00",
                                    end="10:15", reference="synthetic later notice"))
    assert preview(api, selection)["rows"][0]["missing"] == 15
    assert daily_history.gaps(instrument, civil, civil, []) == [day]


@pytest.mark.parametrize("day", ["2024-03-02", "2024-05-18"])
def test_upstox_split_session_preserves_break_and_manual_priority(api, monkeypatch, day):
    civil = datetime.fromisoformat(day).date()
    start = int(datetime.fromisoformat(day + "T09:15:00+05:30").timestamp() * 1000)

    async def timings(path, *, public):
        assert public and path == "/v2/market/timings/" + day
        return [dict(exchange=v, start_time=start, end_time=start + 195 * 60000) for v in ("NSE", "BSE")]

    monkeypatch.setattr(sources, "fetch", timings)
    for synced in asyncio.run(sources.sync_calendar(day)):
        assert synced.breaks == [["10:00", "11:30"]]
        venue = synced.venue
        selection = dict(CASH, start=day, end=day, assets=[dict(ASSET, venue=venue)])
        assert preview(api, selection)["rows"][0]["missing"] == 105
        # Previously cached Upstox responses contained the envelope only.
        envelope = synced.model_copy(update={"breaks": []})
        with db.transaction() as conn:
            conn.execute("UPDATE desk_policy SET payload=? WHERE key=?",
                         (canonical(envelope.model_dump()), f"auto-day/{venue}/{day}"))
        assert calendar.schedule(venue, civil).breaks == synced.breaks
        assert preview(api, selection)["rows"][0]["missing"] == 105
        calendar.save(envelope)
        assert calendar.schedule(venue, civil).breaks == []
        assert preview(api, selection)["rows"][0]["missing"] == 195


def test_historical_cash_calendar_and_revised_closures():
    for day, closed in [
        ("2022-01-26", True), ("2022-10-24", False),
        ("2023-06-28", False), ("2023-06-29", True),
        ("2024-01-22", True), ("2024-05-20", True), ("2024-11-20", True),
        ("2024-11-21", False),
    ]:
        civil = datetime.fromisoformat(day).date()
        assert calendar.resolve_schedule("NSE", civil, None).closed is closed
        if day != "2022-10-24":
            assert calendar.resolve_schedule("BSE", civil, None) is None
    assert calendar.resolve_schedule("NSE", datetime(2021, 12, 31).date(), None) is None


def test_split_session_rejects_break_and_reopens(api, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return cls(2024, 3, 2, hour, minute, tzinfo=tz)

    monkeypatch.setattr(calendar, "datetime", Clock)
    for hour, minute in [(10, 0), (11, 29)]:
        with pytest.raises(HTTPException, match="Outside the configured exchange window"):
            calendar.window("NSE", closing=True)
    hour, minute = 11, 30
    calendar.window("NSE")


def test_register_boundary_splits_even_if_isin_is_reused(api, monkeypatch):
    monkeypatch.setattr(sources, "token", lambda: "fake")
    listing = dict(ASSET, source="https://example.org/test", start=DAY, end=NEXT)
    pin = api.post("/archive/register", json={"listings": [listing, dict(listing, start=NEXT, end=None)]}).json()["id"]
    request = dict(CASH, end=NEXT, registry_id=pin)
    result = enqueue(api, request, preview(api, request))
    assert result.status_code == 200
    assert [(p["start"], p["end"], p["registry_id"]) for _, p in pages()] == [
        (DAY, DAY, pin), (NEXT, NEXT, pin)]


def test_fx_gap_runs_and_overlaps(api):
    before = preview(api, FX)
    assert before["queueable"] == 5
    start = int(datetime(2025, 2, 3, 9, tzinfo=UTC).timestamp())
    with db.transaction() as conn:
        for lo, hi in [(start, start + 3600), (start + 7200, start + 14400)]:
            manifest = canonical(dict(quality=dict(first_ms=lo * 1000, last_ms=hi * 1000 - 1)))
            conn.execute("INSERT INTO historical_imports VALUES (?,?,?,?,?,?,?)",
                         (FEED, "EURUSD", lo, hi, "0"*64, DAY, manifest))
    assert enqueue(api, FX, before).status_code == 409
    current = preview(api, FX)
    assert current["counts"] == {"MISSING": 2, "CLAIMED": 1, "OVERLAP": 2}
    assert current["rows"][1]["last"] == DAY + "T09:59:59.999+00:00"
    assert enqueue(api, FX, current).status_code == 200
    assert [(p["first_hour"], p["last_hour"]) for _, p in pages()] == [(8, 8), (10, 10)]


def test_unsupported_fx_venue_and_closed_days(api):
    unsupported = dict(FX, fx=dict(FX["fx"], symbol="AUDUSD"))
    assert preview(api, unsupported)["counts"] == {"UNSUPPORTED": 5}
    sunday = "2025-02-02"
    weekend = dict(FX, start=sunday, end=sunday, fx=dict(FX["fx"], start=sunday, end=sunday))
    assert preview(api, weekend)["counts"] == {"CLOSED": 5}
    assert not pages()


@pytest.mark.parametrize("req", [
    dict(CASH, assets=[ASSET, dict(ASSET, venue="BSE", isin="INE000A01002", symbol="NEXT")]),
    dict(CASH, assets=[ASSET, ASSET]), dict(CASH, assets=[]), dict(CASH, recover=True),
    dict(CASH, start="2023-01-01"), dict(CASH, end="2025-02-05"),
    dict(FX, fx=dict(FX["fx"], start=NEXT)), dict(FX, assets=[ASSET]),
])
def test_ineligible_selection(api, req):
    assert api.post(PREVIEW, json=req).status_code == 422
    assert not pages()


@pytest.mark.parametrize("change", ["closure", "covered", "identity", "partial", "revision"])
def test_changed_evidence_after_enqueue_stops_dispatch(api, monkeypatch, change):
    monkeypatch.setattr(sources, "token", lambda: "fake")
    monkeypatch.setattr(sources, "india", lambda _: pytest.fail("Stale page dispatched"))
    report = preview(api, CASH)
    job = enqueue(api, CASH, report).json()["job"]
    if change in ("closure", "revision"):
        calendar.save(calendar.Override(venue="NSE", day=DAY, closed=change=="closure",
                                        reference="updated calendar"))
    else:
        minute(count=375 if change == "covered" else 1,
               isin="INE000A01002" if change == "identity" else ASSET["isin"])
    assert asyncio.run(acquisition.consume())
    row = acquisition.progress(job)["rows"][0]
    assert row["status"] == "FAILED" and "Preview gaps again" in row["reason"]
    if change in ("partial", "revision"):
        refreshed = preview(api, CASH)
        assert refreshed["queueable"] == 1 and refreshed["preview"] != report["preview"]
        assert enqueue(api, CASH, refreshed).json()["job"] != job


def test_resume_skips_fx_hour_imported_after_cancel(api, monkeypatch):
    monkeypatch.setattr(acquisition.imports, "download_hours", lambda _: pytest.fail("Stale FX page dispatched"))
    job = enqueue(api, FX, preview(api, FX)).json()["job"]
    acquisition.control(job, "cancel", "FX")
    lo = int(datetime(2025, 2, 3, 10, tzinfo=UTC).timestamp())
    with db.transaction() as conn:
        conn.execute("INSERT INTO historical_imports VALUES (?,?,?,?,?,?,?)",
                     (FEED, "EURUSD", lo, lo+3600, "0"*64, DAY, "{}"))
    acquisition.control(job, "resume", "FX")
    assert asyncio.run(acquisition.consume())
    assert acquisition.progress(job)["counts"] == [{"status": "FAILED", "n": 1}]


def test_retry_rechecks_evidence_and_siblings_are_independent(api, monkeypatch):
    monkeypatch.setattr(sources, "token", lambda: "fake")
    calls = []

    async def fetch(req):
        calls.append(req.start)
        if req.start == DAY:
            raise HTTPException(503)
        return {"id": "fixture"}

    monkeypatch.setattr(sources, "india", fetch)
    request = dict(CASH, start="2025-01-31")
    job = enqueue(api, request, preview(api, request)).json()["job"]
    assert asyncio.run(acquisition.consume())
    minute("2025-01-31", count=375)
    assert asyncio.run(acquisition.consume())
    assert calls == ["2025-01-31", DAY]
    assert [r["status"] for r in acquisition.progress(job)["rows"]] == ["DONE", "QUEUED"]
    minute()
    now = providers.now()
    monkeypatch.setattr(providers, "now", lambda: now + 61_000)
    assert asyncio.run(acquisition.consume())
    assert calls == ["2025-01-31", DAY]
    assert [r["status"] for r in acquisition.progress(job)["rows"]] == ["DONE", "FAILED"]


def test_legacy_queue_keeps_its_original_request(api, monkeypatch):
    calls = []

    async def fetch(req):
        calls.append(req)
        return {"id": "fixture"}

    monkeypatch.setattr(sources, "india", fetch)
    job = api.post("/archive/queue", json=CASH).json()["job"]
    minute(count=375)
    assert asyncio.run(acquisition.consume())
    assert acquisition.progress(job)["complete"] and len(calls) == 1
