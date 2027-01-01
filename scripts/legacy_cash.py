"""Scoped, synthetic India research requests, with no live providers or model traffic."""

import json
from pathlib import Path
from unittest.mock import patch

import httpx


async def exercise(check, stamp):
    from research_backend.app import db, domain, research_lessons
    from research_backend.app.markets import history, providers
    from research_backend.app.markets.contracts import Session

    async def visit(route, **kwargs):
        return await check("markets/" + route, **{"label": "research", **kwargs})

    with (
        patch.object(db, "utc_now", return_value=stamp),
        patch.object(domain, "utc_now", return_value=stamp),
        patch.object(providers, "now", return_value=1767325800000),
        patch.object(providers, "env", return_value=""),
    ):
        day = "2025-01-06"
        stock = "TSTDEMO"
        spec = Session(venue="NSE", symbol=stock, day=day)
        start, end = [int(t.timestamp() * 1000) for t in spec.bounds]
        bars = [[t, 10000, 10010, 9990, 10000, 10000] for t in range(start, end, 60000)]
        bars[29][2:] = [10200, 9990, 10150, 50000]
        bars[59][2:] = [10010, 9700, 9800, 50000]
        history_data = history.publish(spec, "UPSTOX", "TRADE", "NSE_EQ|INE000A01001", bars, end)
        source = history_data["id"]
        await visit(
            "studies",
            body=dict(
                source=source,
                mode="MANUAL",
                side="BUY",
                index=40,
                capital=100000,
                risk_bps=25,
                stop_bps=100,
                reward_bps=2000,
                cost_bps=5,
                friction=1,
                fixed_cost=0,
                max_quantity=1,
                note="Test synthetic",
            ),
        )
        await visit("studies/{key}", values={"key": source})
        scope = dict(venue="NSE", symbols=[stock], provider="UPSTOX", start=day, end=day)
        root = "research-lab"
        await visit(root, body=dict(scope, order_authority=True), label="forbid", status=422)
        preview = await visit(root + "/preview", body=scope)
        saved = await visit(root, body=scope)
        if preview["saved"] or saved["order_authority"] or saved["promotion"] != "BLOCKED":
            raise AssertionError("Unexpected research permissions")
        key = {"venue": "NSE", "key": saved["id"]}
        await visit(root + "/{venue}/{key}", values=key)
        await visit(root + "/{venue}/{key}/window", values=key, query="?offset=0")
        coverage = await visit(root + "/coverage", body=scope)
        key["key"] = coverage["id"]
        path = root + "/coverage/{venue}/{key}"
        await visit(path, values=key)
        await visit(path + "/signals", values=key, query="?offset=0")
        snap = await visit(path + "/snapshot", values=key, query="?offset=0", body={})
        key["key"] = snap["id"]
        await visit(root + "/snapshot/{venue}/{key}", values=key)
        path = root + "/practice-v2"
        with patch.object(research_lessons.secrets, "token_hex", return_value="3" * 32):
            exercise = await visit(path, query="?venue=NSE&source=thin", body={})
        item = {"key": exercise["id"]}
        await visit(path + "/{key}", values=item, query="?venue=NSE")
        await visit(
            path + "/{key}",
            values=item,
            body=dict(side="ABSTAIN", trigger="Insufficient evidence", invalidation="No volume", risk=0, cost=0),
        )
        with patch.object(httpx.Client, "get", side_effect=httpx.ConnectError("Offline fixture")):
            await visit("agents/models")
        await visit("agents/live-ai")
        await visit("agents")
        await visit("agents/replay", query="?day=" + day)
        await visit("agents/india-paper/{venue}", values={"venue": "NSE"})

        design = json.loads((Path(__file__).resolve().parents[1] / "docs/legacy-cash-inputs.json").read_bytes())
        prefix = root + "/experiments"
        trial = await visit(prefix + "/register", body=design["spec"])
        ref = {"key": trial["trial"]}
        await visit(prefix + "/{key}/replay", values=ref, body=design)
        await visit(prefix + "/{key}", values=ref)
