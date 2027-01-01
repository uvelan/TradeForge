"""Exercise archived data with synthetic inputs and cancel every queued page unclaimed."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx


async def exercise(check, stamp):
    from research_backend.app import db, dukascopy_source, historical_import
    from research_backend.app.markets import data_center, providers, sources

    async def visit(route, **kwargs):
        return await check("markets/" + route, **{"label": "archive", **kwargs})

    async def close(result, venue, label):
        assert result["counts"] == [dict(status="QUEUED", n=1)] and result["follow"] is None
        values = dict(job=result["job"])
        if venue == "FX":
            await visit(
                "archive/queue/{job}/{action}",
                values=dict(**values, action="cancel"),
                query="?venue=NSE",
                body={},
                status=409,
                label="wrong-venue",
            )
        cancelled = await visit(
            "archive/queue/{job}/{action}",
            values=dict(**values, action="cancel"),
            query="?venue=" + venue,
            body={},
            label=label,
        )
        saved = await visit("archive/queue/{job}", values=values, label=label)
        assert saved == cancelled and saved["counts"] == [dict(status="CANCELLED", n=1)]
        assert saved["rows"][0]["attempts"] == 0 and saved["follow"] is None

    day = "2025-02-03"
    asset = dict(venue="NSE", symbol="ARCHTEST", isin="INE000A01005")
    opening = datetime.fromisoformat(day + "T09:15:00+05:30")
    bars = [[(opening + timedelta(minutes=i)).isoformat(), 100, 101, 99, 100, 10000] for i in range(375)]
    path = f"/v3/historical-candle/NSE_EQ%7C{asset['isin']}/minutes/1/{day}/{day}"

    async def synthetic_page(url):
        assert url == path
        return {"candles": bars}

    job_file = Path(os.environ["TRADEFORGE_STORAGE"]) / "synthetic-archive-india.json"
    with (
        patch.object(providers, "now", return_value=int(datetime.fromisoformat(stamp).timestamp() * 1000)),
        patch.object(db, "utc_now", return_value=stamp),
        patch.object(providers, "env", return_value=""),
        patch.object(providers, "read", side_effect=AssertionError("Unexpected provider transport")),
        patch.object(dukascopy_source, "download", side_effect=AssertionError("Unexpected BI5 download")),
        patch.object(data_center, "india_job", job_file),
    ):
        # A successful data-center import would enable daily continuation.
        await visit("data-center/india", body=asset, status=503)
        assert not job_file.exists()

        listing = dict(**asset, start=day, source="https://example.invalid/listing")
        register = await visit("archive/register", body=dict(listings=[listing]))
        window = dict(start=day, end=day, registry_id=register["id"])
        selection = dict(kind="INDIA", assets=[asset], **window)
        before = await visit("archive/coverage", body=selection, label="india-missing")
        assert before["queueable"] == 1
        await close(await visit("archive/queue", body=selection), "NSE", "india")
        cohort = await visit("archive/cohort", body=dict(venue="NSE", **window))
        await close(cohort, "NSE", "cohort")
        assert cohort["instruments"] == 1

        with patch.object(sources, "fetch", side_effect=synthetic_page) as gateway:
            archive = await visit("archive/india", body=dict(**asset, **window))
            gateway.assert_awaited_once_with(path)
        assert archive["complete"] and archive["rows"][0]["status"] == "READY"
        after = await visit("archive/coverage", body=selection, label="india-complete")
        assert after["counts"] == {"COMPLETE": 1} and after["queueable"] == 0
        await visit(
            "archive/coverage/queue",
            body=dict(selection=selection, preview=before["preview"], confirm=True),
            label="stale-preview",
            status=409,
        )

        # Reuse the synthetic hour imported by legacy_capture. Its neighbour is intentionally absent.
        start = int(datetime(2025, 7, 14, 10, tzinfo=UTC).timestamp())
        cached = db.one(
            """SELECT source_sha256 FROM historical_imports
            WHERE feed_id=? AND symbol='EURUSD' AND source_start=? AND source_end=?""",
            (historical_import.FEED, start, start + 3600),
        )
        assert cached
        dates = dict(start="2025-07-14", end="2025-07-14")
        hours = dict(symbol="EURUSD", first_hour=10, last_hour=10, **dates)
        fx = await visit("archive/fx", body=hours)
        assert fx["complete"] and fx["rows"][0]["status"] == "CACHED"
        assert fx["rows"][0]["sha256"] == cached["source_sha256"]
        selection = dict(kind="FX", fx=dict(hours, last_hour=11), **dates)
        preview = await visit("archive/coverage", body=selection, label="fx-gap")
        assert preview["counts"] == {"CLAIMED": 1, "MISSING": 1} and preview["queueable"] == 1
        confirmed = dict(selection=selection, preview=preview["preview"], confirm=True)
        await close(await visit("archive/coverage/queue", body=confirmed), "FX", "fx-gap")
        assert not db.one("SELECT 1 FROM archive_follow LIMIT 1")
        assert not db.one("SELECT 1 FROM archive_page WHERE status!='CANCELLED' OR attempts!=0 LIMIT 1")

    await _minutes(visit, day, bars, stamp)


async def _minutes(visit, day, bars, stamp):
    """Parse synthetic instrument and candle responses, then require both fills to use the cache."""
    from research_backend.app import db
    from research_backend.app.markets import providers

    catalog = (
        b"tradingsymbol,exchange,segment,instrument_type,lot_size,instrument_token,tick_size,name\n"
        b"ARCHALT,NSE,NSE,EQ,1,701,0.05,Synthetic\n"
    )
    instrument = "/instruments/NSE"
    candles = "/instruments/historical/701/minute"
    calls = []

    def respond(request):
        assert request.method == "GET" and "authorization" not in request.headers
        assert request.url.host == "api.kite.trade"
        calls.append(request.url.path)
        if request.url.path == instrument:
            assert not request.url.params
            return httpx.Response(200, content=catalog)
        assert request.url.path == candles
        assert dict(request.url.params) == {"from": day + " 09:15:00", "to": day + " 15:29:59"}
        return httpx.Response(200, json={"status": "success", "data": {"candles": bars}})

    def client(venue):
        assert venue == "NSE"
        return httpx.AsyncClient(base_url=providers.KITE, transport=httpx.MockTransport(respond), trust_env=False)

    session = dict(venue="NSE", symbol="ARCHALT", day=day)
    window = dict(venue="NSE", symbols=["ARCHALT"], start=day, end=day)
    now = int(datetime.fromisoformat(stamp).timestamp() * 1000)
    with (
        patch.object(db, "utc_now", return_value=stamp),
        patch.object(providers, "env", return_value=""),
        patch.object(providers, "client", client),
        patch.object(providers, "now", return_value=now) as clock,
    ):
        direct = await visit("history/provider", body=session)
        assert direct["missing"] == 0 and len(direct["bars"]) == 375
        clock.return_value += 1000
        auto = await visit("history/automatic", body=dict(**session, priority=["Kite"]))
        assert auto == dict(direct, attempts=[])
        assert calls == [instrument, candles] * 2
        filled = await visit("fill", body=window)
        automatic = await visit("fill/automatic", body=dict(**window, priority=["Kite"]))
        for rows in (filled, automatic):
            assert len(rows) == 1 and rows[0]["id"] == direct["id"] and rows[0]["status"] == "CACHED"
        assert calls == [instrument, candles] * 2 + [instrument]
