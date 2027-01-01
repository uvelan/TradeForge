"""Offline manual desk receipts. All transports are in-memory and no external order can be sent."""

import json
from contextlib import asynccontextmanager
from datetime import datetime
from unittest.mock import patch
from uuid import UUID

import httpx


async def _practice(visit, stamp):
    from research_backend.app.markets import providers, tickets

    fake = dict(
        OANDA_PRACTICE_ACCOUNT="00000",
        OANDA_PRACTICE_TOKEN="fixture",
        OANDA_PRACTICE_ORDERS="MANUAL",
        OANDA_MAX_UNITS="1",
        OANDA_MAX_RISK_USD="1",
    )
    now = int(datetime.fromisoformat(stamp).timestamp() * 1000)
    key = UUID(int=9901)
    tag = "TF" + key.hex
    account = "/accounts/00000"
    calls = []

    def answer(req):
        if req.url.host != "fixture.invalid" or "authorization" in req.headers:
            raise AssertionError("Synthetic requests only")
        if not req.url.path.startswith(account + "/"):
            raise AssertionError("Unexpected fixture account")
        endpoint = req.url.path.removeprefix(account)
        calls.append((req.method, endpoint))
        if (req.method, endpoint) == ("POST", "/orders"):
            expected = dict(
                type="MARKET",
                instrument="EUR_USD",
                units="1",
                priceBound="1.10002",
                timeInForce="FOK",
                positionFill="OPEN_ONLY",
                clientExtensions={"id": tag},
                stopLossOnFill={"price": "1.09900"},
                takeProfitOnFill={"price": "1.10200"},
            )
            if json.loads(req.content) != {"order": expected}:
                raise AssertionError("Unexpected fixture ticket")
            return httpx.Response(201, json={"orderCancelTransaction": {"orderID": "test"}})
        if req.method != "GET":
            raise AssertionError("Unexpected method")
        return httpx.Response(
            200,
            json={
                "/summary": {"account": dict(currency="USD", openTradeCount=0, pendingOrderCount=0)},
                "/pricing": {
                    "prices": [
                        dict(
                            instrument="EUR_USD",
                            time=stamp,
                            tradeable=True,
                            bids=[dict(price="1.10000")],
                            asks=[dict(price="1.10002")],
                        )
                    ]
                },
                "/orders/@" + tag: {
                    "order": dict(
                        id="test", instrument="EUR_USD", state="CANCELLED", clientExtensions=dict(id=tag), units="1"
                    )
                },
            }[endpoint],
        )

    @asynccontextmanager
    async def client(venue):
        if venue != "FX":
            raise AssertionError("Unexpected profile")
        async with httpx.AsyncClient(
            base_url="https://fixture.invalid", transport=httpx.MockTransport(answer), trust_env=False
        ) as stub:
            yield stub

    ticket = dict(
        venue="FX", symbol="EURUSD", side="BUY", quantity=1, price="1.10002", stop="1.09900", target="1.10200"
    )
    with (
        patch.object(providers, "client", client),
        patch.object(providers, "now", return_value=now),
        patch.object(providers, "env", side_effect=lambda k: fake.get(k, "")),
        patch.object(tickets, "uuid4", return_value=key),
    ):
        await visit("tickets/preview", body=dict(ticket, quantity=2), status=422, label="size-limit")
        preview = await visit("tickets/preview", body=ticket)
        cmd = {"id": preview["id"], "phrase": preview["phrase"]}
        confirmation = await visit("tickets/confirm", body=cmd)
        if confirmation["status"] != "CANCELLED":
            raise AssertionError("Expected synthetic cancellation")
        await visit("tickets/confirm", body=cmd, status=409, label="duplicate")
        result = await visit("tickets/{key}/reconcile", values={"key": key.hex}, body={})
        if result["state"] != "CANCELLED" or calls.count(("POST", "/orders")) != 1:
            raise AssertionError("Repeated or unreconciled synthetic ticket")


async def _locked(visit):
    from research_backend.app import db
    from research_backend.app.markets import providers

    # The research build always denies both Kite order routes, even with valid syntax.
    with patch.object(providers, "client", side_effect=AssertionError("Unexpected broker access")) as disabled:
        await visit(
            "broker/preview",
            status=403,
            label="permanent-denial",
            body=dict(venue="NSE", symbol="TEST", action="ENTRY", side="BUY", quantity=1, price="100.00"),
        )
        await visit("broker/send", status=403, label="permanent-denial", body=dict(id="0" * 32, phrase="fixture"))
        disabled.assert_not_called()
        if db.rows("SELECT id FROM desk_command"):
            raise AssertionError("Unexpected broker command")


async def _breakout(visit, stamp):
    from research_backend.app import main
    from research_backend.app.markets import auto_breakout, minute_routing

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(stamp).astimezone(tz)

    async def read(req, name, cutoff, minutes=1):
        if req.symbol != "EURUSD" or minutes != 1:
            raise AssertionError("Unexpected request")
        return [
            [cutoff - 86400000 + i * 60000, 100010, 100050, 100000, 100020, 60]
            for i in range(1440)
            if name != "MT5" or i != 750
        ], name

    with (
        patch.object(auto_breakout, "datetime", Frozen),
        patch.object(main, "utc_now", return_value=stamp),
        patch.object(minute_routing, "candidate", side_effect=read),
    ):
        response = await visit(
            "breakout",
            body=dict(venue="FX", symbol="EURUSD", timeframe="M5", priority=["MT5", "Dukascopy"]),
            status=201,
        )
        if response["result"]["source"] != "Dukascopy" or response["result"]["bars"] != 288:
            raise AssertionError("Incomplete feed won over complete feed")


async def exercise(check, stamp):
    async def visit(route, **kwargs):
        return await check("markets/" + route, **{"label": "offline-manual", **kwargs})

    await _locked(visit)
    await _practice(visit, stamp)
    await _breakout(visit, stamp)
    await _local_controls(visit, stamp)
    await _mobile(visit)


async def _local_controls(visit, stamp):
    from urllib.parse import parse_qs, urlsplit

    from research_backend.app import main
    from research_backend.app.markets import kite, kite_store, providers

    now = int(datetime.fromisoformat(stamp).timestamp() * 1000)
    profile = {
        "KITE_API_KEY": "FIXTURE",
        "KITE_API_SECRET": "DUMMY_ONLY",
        "KITE_USER_ID": "SYNTH",
        "KITE_DAILY_LOSS_INR": "1",
    }

    def settings(name):
        return providers._token if name == "KITE_ACCESS_TOKEN" else profile.get(name, "")

    @asynccontextmanager
    async def client(venue):
        if venue != "NSE":
            raise AssertionError("Unexpected simulated venue")
        yield object()

    async def read(_client, path):
        return {
            "/user/profile": dict(user_id="SYNTH", exchanges=[]),
            "/portfolio/positions": dict(net=[], day=[]),
            "/orders": [],
        }[path]

    with (
        patch.object(providers, "client", client),
        patch.object(providers, "get", side_effect=read),
        patch.object(providers, "env", side_effect=settings),
        patch.object(providers, "now", return_value=now),
        patch.object(providers, "_token", ""),
        patch.object(providers, "_token_expiry", None),
        patch.object(kite, "exchange", return_value="synthetic") as exchange,
        patch.object(kite_store, "path", return_value=None),
        patch.object(main.app.state, "kite_connection", None, create=True),
        patch.object(main.app.state, "kite_attempt", None, create=True),
        patch.object(main.app.state, "kite_result", None, create=True),
        patch.object(kite, "secrets") as fake,
    ):
        import secrets

        fake.token_urlsafe.side_effect = ["fixture-state", "fixture-browser"]
        fake.token_hex.return_value = "ui"
        fake.compare_digest = secrets.compare_digest
        result = await visit("kite/login", body={})
        # Do not follow the link. The regular ASGI test client owns only fixture cookies.
        args = parse_qs(urlsplit(result["url"]).query)
        state = parse_qs(args["redirect_params"][0])["tf_kite"][0]
        session = await visit("kite/session", body=dict(state=state, request_token="dummy-only"))
        exchange.assert_awaited_once_with("dummy-only")
        if not session["session"] or session["connection"] != "ui":
            raise AssertionError("Unexpected synthetic UI state")
        await visit("broker/lock", body={})
        await visit("broker/unlock", body={"phrase": "UNLOCK SYNTH"})
        await visit("broker/lock", body={}, label="restore-synthetic-lock")
        await visit("kite/disconnect", body={})


async def _mobile(visit):
    import os
    from pathlib import Path

    from research_backend.app import event_credentials as vault

    target = Path(os.environ["TRADEFORGE_STORAGE"]).resolve(strict=True) / "fake-recipient.bin"
    scratch = {}

    def storage(data, entropy, decrypt=False):
        # Only an inert identifier may reach disposable storage.
        if decrypt:
            return scratch[data]
        identity = b"synthetic-recipient"
        scratch[identity] = data
        return identity

    with (
        patch.object(vault, "path", return_value=target),
        patch.object(vault.kite_store, "protect", side_effect=storage),
        patch.object(vault, "secrets") as random,
    ):
        random.token_bytes.return_value = bytes(32)
        original = await visit("events/mobile")
        request = dict(consent=True, bot_token="12345:" + ("X" * 32), chat_id="1", revision=original["revision"])
        saved = await visit("events/mobile/save", body=request)
        if not saved["enabled"] or target.read_bytes() != b"synthetic-recipient":
            raise AssertionError("Unexpected fixture recipient")
        disabled = await visit("events/mobile/forget", body=dict(revision=saved["revision"]))
        if disabled["enabled"] or vault.binding() is not None:
            raise AssertionError("Recipient remained enabled")
        scratch.clear()
