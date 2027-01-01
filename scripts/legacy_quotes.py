"""Synthetic market reads. Transport accepts only enumerated GETs with no authentication headers."""

from contextlib import asynccontextmanager
from datetime import datetime
from unittest.mock import call, patch

import httpx


async def exercise(check, stamp):
    from research_backend.app import main, quote_recording
    from research_backend.app.markets import kite_store, providers, sources

    async def visit(route, **kwargs):
        return await check("markets/" + route, **{"label": "simulated", **kwargs})

    now = int(datetime.fromisoformat(stamp).timestamp() * 1000)
    calls = []

    def reply(request):
        if request.method != "GET" or "authorization" in request.headers:
            raise AssertionError("Only anonymous synthetic reads")
        path = request.url.path
        calls.append(path)
        if path == "/quote":
            if request.url.params.multi_items() != [("i", "NSE:TEST")]:
                raise AssertionError("Unexpected instrument")
            data = {
                "NSE:TEST": dict(
                    timestamp=stamp,
                    last_price=100,
                    volume=500,
                    depth={"buy": [dict(price=99, quantity=50)], "sell": [dict(price=101, quantity=50)]},
                )
            }
        else:
            data = {
                "/user/profile": dict(user_id="SYNTH", exchanges=[]),
                "/portfolio/positions": dict(net=[], day=[]),
                "/orders": [],
            }[path]
        return httpx.Response(200, json=dict(status="success", data=data))

    @asynccontextmanager
    async def client(venue):
        if venue != "NSE":
            raise AssertionError("Invalid venue")
        async with httpx.AsyncClient(
            base_url=providers.KITE, trust_env=False, transport=httpx.MockTransport(reply)
        ) as local:
            yield local

    with (
        patch.object(quote_recording, "now_ms", return_value=now),
        patch.object(providers, "client", client),
        patch.object(providers, "now", return_value=now) as clock,
        patch.object(kite_store, "path", return_value=None),
        patch.object(kite_store, "forget") as discard,
        patch.object(kite_store, "save", side_effect=AssertionError("Persistence disabled")),
        patch.object(providers, "env", return_value="") as env,
        patch.object(providers, "_kite", None),
        patch.object(providers, "_upstox", None),
        patch.object(providers, "_kite_source", None),
        patch.object(providers, "_upstox_source", None),
        patch.object(providers, "_token", ""),
        patch.object(providers, "_token_expiry", None),
    ):
        recording = await check("market/engine/schedule", body=dict(enabled=False, revision=0))
        if recording["enabled"]:
            raise AssertionError("Expected disabled schedule")
        await visit("schedule", body=dict(enabled=False, venue="NSE"))
        await visit("broker/lock", body={})
        book = await visit("broker/read", query="?venue=NSE", body={})
        if book["direct"] or not book["blocked"] or book["active"] or book["gross"]:
            raise AssertionError("Expected locked empty synthetic book")
        await visit("positions", query="?venue=NSE", body={})
        await visit("quotes", body=dict(venue="NSE", symbols=["TEST"]))
        clock.return_value = now + 2000
        monitor = await visit(
            "monitor", body=dict(venue="NSE", symbol="TEST", priority=["Kite", "Upstox"], yahoo_fallback=False)
        )
        if monitor["selected"] != "Kite" or monitor["alert"]:
            raise AssertionError("Expected a single fresh source")
        # No real profile, secrets or login. Test session-only validation and
        # verify that the backing store never receives any supplied values.
        await visit(
            "kite/credentials", body=dict(api_key="TEST", api_secret="SYNTHETIC", user_id="SYNTH", remember=False)
        )
        await visit("upstox/credentials", body=dict(token="PLACEHOLDER_ONLY", remember=False))
        if discard.call_args_list != [call(), call(upstox=True)]:
            raise AssertionError("Unexpected backing store calls")
        fields = dict(KITE_API_KEY="TEST", KITE_ACCESS_TOKEN="fixture", UPSTOX_ACCESS_TOKEN="fixture")
        env.side_effect = lambda key: fields.get(key, "")
        with (
            patch.object(main.app.state, "kite_connection", "fixture", create=True),
            patch.object(sources, "fetch", return_value={}) as read,
        ):
            kite = await visit("kite/check", body={})
            upstox = await visit("upstox/check", body={})
            read.assert_awaited_once_with(
                "/v2/market-quote/quotes", {"instrument_key": "NSE_EQ|INE002A01018,BSE_EQ|INE002A01018"}
            )
            if set(kite["venues"].values()) != {"disabled"} or set(upstox["venues"].values()) != {"no_quote"}:
                raise AssertionError("Unexpected market access")
        if calls != [
            "/user/profile",
            "/portfolio/positions",
            "/orders",
            "/portfolio/positions",
            "/quote",
            "/quote",
            "/user/profile",
        ]:
            raise AssertionError("Unexpected quote requests")

    await annual(visit, stamp)


async def annual(visit, stamp):
    import json

    from research_backend.app.markets import financials, providers

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(stamp).astimezone(tz)

    responses = {
        "profile": [dict(symbol="TEST.NS", currency="INR", sector="Synthetic")],
        "earnings": [dict(symbol="TEST.NS", date="2025-05-14", epsActual=12, epsEstimated=10)],
    }
    for name, data in (
        ("key-metrics", dict(marketCap=10000, enterpriseValue=10500, returnOnInvestedCapital=0.1)),
        ("income-statement", dict(ebitda=1400, revenue=4300)),
        ("balance-sheet-statement", dict(totalDebt=1500, cashAndCashEquivalents=1000)),
        ("cash-flow-statement", dict(freeCashFlow=500)),
    ):
        responses[name] = [
            dict(
                data, symbol="TEST.NS", period="FY", reportedCurrency="INR", date=f"{year}-03-31", scope="CONSOLIDATED"
            )
            for year in (2023, 2024, 2025)
        ]

    async def read(client, endpoint, *, params, limit):
        if params["symbol"] != "TEST.NS" or params["apikey"] != "fixture" or limit != 2_000_000:
            raise AssertionError("Unexpected statement request")
        return json.dumps(responses.pop(endpoint)).encode()

    with (
        patch.object(financials, "datetime", Frozen),
        patch.object(providers, "now", return_value=int(datetime.fromisoformat(stamp).timestamp() * 1000)),
        patch.object(providers, "env", side_effect=lambda k: "fixture" if k == "FMP_KEY" else ""),
        patch.object(providers, "read", side_effect=read),
    ):
        await visit("annual", body={"venue": "NSE", "symbol": "TEST"})
        if responses:
            raise AssertionError("Statement inputs skipped")
