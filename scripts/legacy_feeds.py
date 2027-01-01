"""Strict synthetic provider transcripts for offline public feeds and company research."""

import json
from contextlib import contextmanager
from unittest.mock import patch

import httpx


@contextmanager
def _public_reads(*expected):
    """Check the exact requests before handing synthetic bytes to the real parsers."""
    from research_backend.app.markets import providers

    calls = 0

    async def read(connection, path, *, params=None, limit=4_000_000):
        nonlocal calls
        request = connection.build_request("GET", path, params=params)
        if calls >= len(expected):
            raise AssertionError("Unexpected additional public feed request")
        url, size, payload = expected[calls]
        if str(request.url) != url or "authorization" in request.headers or limit != size:
            raise AssertionError(f"Unexpected public feed request at step {calls + 1}")
        calls += 1
        if isinstance(payload, httpx.ReadTimeout):
            raise payload
        return payload

    with patch.object(providers, "read", read):
        yield
    if calls != len(expected):
        raise AssertionError(f"Expected {len(expected)} public feed requests, received {calls}")


async def _company(visit, asset, stamp, when):
    from research_backend.app.markets import sources

    instrument = "BSE_EQ|INE000A01001"
    root = "/v2/fundamentals/INE000A01001/"
    statements = dict(type="consolidated", fs="true")
    quote = dict(
        instrument_token=instrument,
        symbol="TSTDEMO",
        timestamp=stamp,
        last_price=100,
        volume=500,
        depth=dict(buy=[dict(price=99, quantity=1)], sell=[dict(price=101, quantity=1)]),
    )
    story = dict(article_link="https://example.org/news", heading="Fixture guidance", published_time=when - 100)
    expected = [
        ("/v2/market-quote/quotes", {"instrument_key": instrument}, {instrument: quote}),
        (root + "income-statement", dict(statements, time_period="yearly"), {}),
        (root + "income-statement", dict(statements, time_period="quarterly"), {}),
        (root + "cash-flow", statements, {}),
        (root + "balance-sheet", statements, {}),
        (root + "share-holdings", {}, {}),
        (root + "profile", {}, {}),
        (root + "competitors", {}, {}),
        (root + "key-ratios", {}, {}),
        (root + "corporate-actions", {}, {}),
        ("/v2/news", dict(category="instrument_keys", instrument_keys=instrument), {instrument: [story]}),
    ]
    calls = 0

    async def fetch(path, params=None, *, public=False):
        nonlocal calls
        if public or calls >= len(expected) or (path, params) != expected[calls][:2]:
            raise AssertionError(f"Unexpected scoped company request at step {calls + 1}")
        payload = expected[calls][2]
        calls += 1
        return payload

    with patch.object(sources, "fetch", fetch):
        company = await visit("company", body=asset)
    if calls != len(expected) or company["imported_facts"] != 1:
        raise AssertionError("Scoped company evidence was lost")


async def exercise(check, stamp):
    from research_backend.app.markets import providers

    async def visit(path, **kw):
        return await check("markets/" + path, **{"label": "feeds", **kw})

    day = "2025-01-06"
    when = 1767325800000
    flows = "https://www.nseindia.com/api/fiidiiTradeReact"
    feeds = {
        "membership/sync": [
            (
                "https://raw.githubusercontent.com/aditya-jha/nse-historical-membership/"
                "86933d1e37e31f71fa0879cb1bb18b6bd4236f68/index_history/data/index_membership_history.csv",
                12_000_000,
                b"index_name,valid_from,valid_to,symbol,source\nNifty 500,2025-01-01,,TSTDEMO,fixture\n",
            )
        ],
        "nse/activity": [
            (
                "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_06012025.csv",
                8_000_000,
                b"SERIES,DELIV_QTY,SYMBOL,DATE1,TTL_TRD_QNTY\nEQ,20,TSTDEMO,06-Jan-2025,40\n",
            )
        ],
        "nse/flows": [
            (
                flows,
                256_000,
                json.dumps(
                    [
                        dict(category=name, date="06-Jan-2025", netValue=value)
                        for name, value in (("FII", -10), ("DII", 10))
                    ]
                ).encode(),
            )
        ],
        "nse/announcements": [
            (
                "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml",
                12_000_000,
                b"""<rss><channel><item><title>TSTDEMO announces results</title>
            <link>https://nsearchives.nseindia.com/example.pdf</link>
            <pubDate>Mon, 06 Jan 2025 10:00:00 +0530</pubDate></item></channel></rss>""",
            )
        ],
        "notices": [
            (
                "https://rbi.org.in/pressreleases_rss.xml",
                2_000_000,
                b"""<rss><channel><item><title>Policy announcement</title>
             <link>https://rbi.org.in/fixture-press</link>
             <pubDate>Mon, 06 Jan 2025 10:00:00 +0530</pubDate></item></channel></rss>""",
            ),
            (
                "https://rbi.org.in/notifications_rss.xml",
                2_000_000,
                b"""<rss><channel><item><title>Policy implementation notice</title>
             <link>https://rbi.org.in/fixture-notice</link>
             <pubDate>Mon, 06 Jan 2025 11:00:00 +0530</pubDate></item></channel></rss>""",
            ),
        ],
        "archive/bse-day": [
            (
                "https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_20250106_F_0000.csv",
                8_000_000,
                b"ISIN,TckrSymb,TradDt,Src,Sgmt,FinInstrmTp,OpnPric,HghPric,LwPric,ClsPric,PrvsClsgPric,FinInstrmId,SctySrs,TtlTradgVol\n"
                b"INE000A01001,TSTDEMO,2025-01-06,BSE,CM,STK,100,103,99,102,101,500001,A,1000\n",
            )
        ],
    }
    with (
        patch.object(providers, "now", return_value=when),
        patch.object(providers, "env", return_value=""),
        patch.object(providers, "throttle", return_value=None),
    ):
        asset = dict(venue="BSE", isin="INE000A01001", symbol="TSTDEMO")
        for route, reads in feeds.items():
            with _public_reads(*reads):
                result = await visit(
                    route,
                    body=dict(asset, day=day) if route == "archive/bse-day" else {},
                    query="?day=" + day if route == "nse/activity" else "",
                )
            if route == "notices" and result["added"] != 4:
                raise AssertionError("Each RBI source must contribute a fact for each venue")
            if route == "archive/bse-day":
                await visit("reports", query="?kind=BSE_DAILY")
                await visit("reports/{key}", values={"key": result["id"]})
        await visit("membership", query="?day=" + day)
        await visit("preferences")
        with _public_reads((flows, 256_000, httpx.ReadTimeout("offline"))):
            await visit("nse/flows", body={}, label="outage", status=502)
        await visit("calendar", body=dict(venue="BSE", day="2025-01-11", closed=True, reference="Synthetic closure"))
        await visit(
            "calendar/import",
            body=dict(days=[dict(venue="BSE", day="2025-01-12", closed=True, reference="https://example.org/fixture")]),
        )
        # No timings. The handler independently checks the holiday for both exchanges.
        holiday = (
            "https://api.upstox.com/v2/market/holidays/2025-01-19",
            8_000_000,
            b'{"status":"success","data":[{"date":"2025-01-19","closed_exchanges":["NSE","BSE"]}]}',
        )
        with _public_reads(
            ("https://api.upstox.com/v2/market/timings/2025-01-19", 8_000_000, b'{"status":"success","data":[]}'),
            holiday,
            holiday,
        ):
            await visit("calendar/sync", body={}, query="?day=2025-01-19")
        await _company(visit, asset, stamp, when)
