"""Synthetic capture and alert records. No recorder, desktop delivery or trading scheduler runs."""

from unittest.mock import patch
from uuid import UUID


async def exercise(check, stamp):
    from research_backend.app import db, domain, event_store, main
    from research_backend.app.markets import capture, forward, price_alerts, providers

    async def visit(path, **kw):
        return await check("markets/" + path, **{"label": "frozen-desk", **kw})

    async def inline(fn, *args):
        return fn(*args)

    now = 1767325800000
    key = "a" * 32
    recorder = capture.Recorder()
    with (
        patch.object(capture, "owned_thread", side_effect=inline),
        patch.object(domain, "utc_now", return_value=stamp),
        patch.object(db, "utc_now", return_value=stamp),
        patch.object(providers, "now", return_value=now) as clock,
        patch.object(providers, "env", return_value=""),
        patch.object(event_store, "uuid4", return_value=UUID(int=9101)),
        patch.object(event_store, "_binding", return_value=None),
        patch.object(price_alerts, "uuid4", return_value=UUID(int=9102)),
        patch.object(forward, "uuid4", return_value=UUID(int=9103)),
        patch.object(main.app.state, "markets_recorder", recorder, create=True),
    ):
        await visit("capabilities")
        await visit("explanations", query="?case=CONCENTRATION")
        await visit("methods/practice/observe", query="?method=cash.signal.trend")
        await visit("feeds/check", body=dict(venue="NSE", symbol="TEST", isin="INE000A01001"))
        settings = await visit("events/preferences")
        await visit("events/preferences", body=dict(settings, desktop=True, mobile=False))
        with db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            event_store.emit(
                conn,
                key="9" * 64,
                stage="FILL",
                severity="INFO",
                mode="PAPER",
                at_ms=now,
                venue="NSE",
                symbol="TEST",
                reason="CONFIRMED",
                lesson="paper.reservations.v1",
            )
        claim = await visit("events/desktop/next", body={})
        token = {"token": claim["token"]}
        await visit("events/desktop/verify", body=token)
        await visit("events/desktop/complete", body=dict(token, success=False, reason="UNAVAILABLE"))
        with db.transaction() as conn:
            conn.execute(
                """INSERT INTO market_capture (id,venue,provider,symbols,started,deadline,heartbeat,state)
                           VALUES(?,?,?,?,?,?,?,'RUNNING')""",
                (key, "NSE", "TEST", '["TEST"]', now, now + 600000, now),
            )
        alert = dict(session=key, symbol="TEST", edge="ABOVE", price="101.00")
        current = await visit("alerts", body=alert)
        ref = {"key": current["id"]}
        await visit("alerts/{key}/{action}", values=dict(ref, action="pause"), body={})
        rows = await visit("alerts", query="?session=" + key)
        await visit("alerts/{key}/edit", values=ref, body=dict(alert, edge="BELOW", revision=rows[0]["revision"]))
        rules = dict(
            capital=100000, risk=25, daily_loss=50, stop=100, reward=2, slots=1, slip=1, window=15, volume_pct=120
        )
        await visit("cash-rules", body=dict(venue="NSE", name="Fixture only", expected=0, rules=rules))
        record = await visit("forward", body=dict(session=key, rules=dict(rules, manual_paper=True)))
        params = {"key": record["id"]}
        for seq, price in enumerate((10000, 10000, 10400), 1):
            at = now + 60000 + seq * 1000
            clock.return_value = at
            with db.transaction() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("UPDATE market_capture SET observations=?,heartbeat=? WHERE id=?", (seq, at, key))
                conn.execute(
                    """INSERT INTO market_quote(session,seq,symbol,observed,received,bid,ask,last,volume,quality)
                   VALUES(?,?,'TEST',?,?,?,?,?,10000,'OBSERVED')""",
                    (key, seq, at, at, price - 1, price + 1, price),
                )
            forward.step(record["id"], clock=clock)
            if seq == 1:
                cmd = dict(session=key, symbol="TEST", cursor=seq, action="BUY")
                action = await visit("forward/{key}/instruction", values=params, body=cmd)
                if action["routing"]:
                    raise AssertionError("Paper-only instruction")
        await visit("live/{key}", values={"key": key}, query="?symbol=TEST")
        await visit("forward/{key}/replay", values=params, query="?session=" + key + "&through=3")
        await visit("forward/{key}/halt", values=params, body={})
        forward.step(record["id"], clock=clock)
        journal = await visit("forward/{key}/journal", values=params, body={})
        if len(journal["trades"]) != 1 or journal["cursor"] != 3:
            raise AssertionError("Expected a single closed simulated trade")
        await visit("forward/{key}/audit", values=params, body={})
        values = {"key": key}
        await visit("captures/{key}/stop", values=values, body={})
        await visit("captures/{key}", values=values)
        await visit("captures/{key}/quotes.jsonl", values=values)
        if recorder.tasks:
            raise AssertionError("Unexpected recorder activity")
