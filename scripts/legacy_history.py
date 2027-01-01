"""Closed Indian cash sessions and research-only validation. No live feeds or order routing."""

from datetime import datetime
from json import dumps
from unittest.mock import patch

import httpx


def _sessions():
    from research_backend.app.markets import history
    from research_backend.app.markets.contracts import Session

    # One range break per day, with a losing fourth day in the holdout.
    sessions = []
    for day in range(1, 6):
        spec = Session(venue="NSE", symbol="SYNTH", day=f"2021-02-{day:02}")
        start, end = (int(t.timestamp() * 1000) for t in spec.bounds)
        bars = [[t, 10000, 10005, 9995, 10000, 100] for t in range(start, end, 60000)]
        bars[35][2:] = [10050, 9995, 10050, 300]
        bars[36][1:5] = [10050, 10050, 9900, 9900] if day == 4 else [10050, 10200, 10050, 10200]
        sessions.append(history.publish(spec, "SYNTHETIC", "TRADE", "fixture", bars, end))
    return sessions


async def _draft(visit, rules, day):
    from research_backend.app.markets import providers

    candidate = dict(supported=True, signal="RANGE", side="BUY", window=10, volume_pct=120, structure=[])
    response = {"message": {"content": dumps(candidate)}}
    endpoint = "http://127.0.0.1:11434/api/chat"
    request = httpx.Request("POST", endpoint)
    # Exercise the response parser with synthetic model output. Never start or contact a model.
    with (
        patch.object(providers, "env", side_effect=lambda key: "fixture" if key == "OLLAMA_MODEL" else ""),
        patch.object(
            httpx.AsyncClient,
            "post",
            side_effect=[
                httpx.Response(200, request=request, json=response),
                httpx.Response(200, request=request, json={"message": {"content": dumps({"topic": "STOP"})}}),
            ],
        ) as post,
    ):
        result = await visit(
            "cash-rules/draft", body=dict(description="Study a ten minute opening range break.", rules=rules)
        )
        daily = await visit("daily-review", query=f"?venue=NSE&day={day}", body={})
        if result["routing"] or result["verified"] or daily["verified"]:
            raise AssertionError("Synthetic draft acquired authority")
        if post.await_count != 2 or any(call.args != (endpoint,) for call in post.await_args_list):
            raise AssertionError("Unexpected model request")
    return result["rules"]


async def _study(visit, session):
    source = session["id"]
    study = await visit(
        "studies",
        body=dict(
            source=source,
            mode="MANUAL",
            index=35,
            side="BUY",
            capital=100000,
            risk_bps=50,
            stop_bps=50,
            reward_bps=20000,
            cost_bps=1,
            friction=1,
            fixed_cost=1,
            max_quantity=100,
            note="Synthetic stop exercise.",
        ),
    )
    if study["result"]["reason"] != "STOP":
        raise AssertionError("Expected a stopped historical study")
    await visit("studies/{key}", values={"key": source})
    await visit("practice/{key}", values={"key": study["id"]}, query="?answer=STOP", body={})
    await visit("review", body=dict(source=source, index=35, plan="Review the last closed minute.", use_model=False))


async def _validation(visit, sessions):
    rules = dict(capital=100000, risk=50, daily_loss=150, stop=50, reward=2, slots=3, slip=5, window=10, volume_pct=100)
    rules = await _draft(visit, rules, sessions[3]["day"])
    saved = await visit("cash-rules", body=dict(venue="NSE", name="Synthetic range", expected=0, rules=rules))
    source = sessions[0]["id"]
    result = await visit("cash-rules/replay", body=dict(source=source, version=saved["id"], index=35))
    if result["status"] != "BUY" or result["routing"]:
        raise AssertionError("Expected a research-only range signal")

    run = dict(ids=[s["id"] for s in sessions], rules=rules, rule_id=saved["id"])
    split = dict(run, holdout=sessions[3]["day"])
    await visit("portfolio", body=split)
    await visit("discover", body=split)
    validation = await visit("walk-forward", body=dict(run, train=3, test=1, paths=100))
    if validation["tested_days"] != 2 or any(max(f["train"]) >= min(f["test"]) for f in validation["folds"]):
        raise AssertionError("Expected two independent held-out days")
    await visit("reports/{key}", values={"key": validation["id"]})


async def _dispute(visit, session):
    from research_backend.app.markets import history
    from research_backend.app.markets.contracts import Session

    source = session["id"]
    bars = [row.copy() for row in session["bars"]]
    bars[10][4] += 1
    spec = Session(venue=session["venue"], symbol=session["symbol"], day=session["day"])
    other = history.publish(spec, "SYNTHETIC", "TRADE", "other", bars, session["end"])
    comparison = await visit("archive/compare", body=dict(left=source, right=other["id"]))
    if comparison["mismatches"] != 1:
        raise AssertionError("Expected one disputed close")
    await visit("history/{key}", values={"key": source}, status=409, label="quarantined")
    await visit(
        "sessions/resolve", body=dict(selected=source, reviewer="Fixture", rationale="Keep original synthetic close.")
    )
    await visit("history/{key}", values={"key": source})


async def _recording(visit, session):
    from research_backend.app import db

    # Seed an already closed tape. A quote that arrived after minute two
    # closed cannot become part of either the second or third candle.
    key = "8" * 32
    start = session["start"]
    end = start + 3 * 60_000
    quotes = [(1000, 1100, 10000), (30000, 30100, 10100), (119900, 120100, 10200)]
    with db.transaction() as conn:
        conn.execute(
            """INSERT INTO market_capture(id,venue,provider,symbols,started,deadline,heartbeat,state,observations,ended)
               VALUES(?,?,?,?,?,?,?,'STOPPED',?,?)""",
            (key, "NSE", "SYNTHETIC", dumps(["SYNTH"]), start, end, end, len(quotes), end),
        )
        conn.executemany(
            """INSERT INTO market_quote(session,seq,symbol,observed,received,bid,ask,last,volume,quality)
               VALUES(?,?,'SYNTH',?,?,?,?,?,100,'OBSERVED')""",
            [
                (key, i, start + observed, start + received, p - 1, p + 1, p)
                for i, (observed, received, p) in enumerate(quotes, 1)
            ],
        )
    data = await visit("history/recording", body=dict(venue="NSE", symbol="SYNTH", day=session["day"], session=key))
    if (
        data["basis"] != "SAMPLED_LAST"
        or data["missing"] != 2
        or data["bars"] != [[start, 10000, 10100, 10000, 10100, 2]]
    ):
        raise AssertionError("Late sample changed the closed minute")


async def _blocked(visit):
    from research_backend.app.markets import broker

    feature = await visit(
        "features/check", body=dict(revision="0" * 64, primary="a" * 64, peers=["b" * 64], frame="M1", lookback=5)
    )
    if feature["assessment"]["ready"] or feature["order_authority"]:
        raise AssertionError("A missing stream cannot establish readiness")
    if await visit("features/{key}", values={"key": feature["id"]}) != feature:
        raise AssertionError("Feature receipt failed to replay")

    # A blocked synthetic book exercises replacement math without account or order access.
    order = dict(id="111", type="LIMIT", product="MIS", quantity=2, price=10000, filled=0)
    book = dict(active=[order], gross=20000, blocked=True, unsupported=False)
    with patch.object(broker, "snapshot", return_value=book) as snapshot:
        result = await visit("exposure", body=dict(order=order["id"], price_paise=10100))
        snapshot.assert_awaited_once_with("NSE")
    if result["routing"] or not result["blocked"] or result["projected"] != 20200:
        raise AssertionError("Blocked exposure estimate changed")


async def exercise(check, stamp):
    from research_backend.app import db, domain
    from research_backend.app.markets import providers

    async def visit(route, **kwargs):
        return await check("markets/" + route, **{"label": "history", **kwargs})

    with (
        patch.object(db, "utc_now", return_value=stamp),
        patch.object(domain, "utc_now", return_value=stamp),
        patch.object(providers, "now", return_value=int(datetime.fromisoformat(stamp).timestamp() * 1000)),
        patch.object(providers, "env", return_value=""),
    ):
        sessions = _sessions()
        await _study(visit, sessions[3])
        await _validation(visit, sessions)
        await _dispute(visit, sessions[-1])
        await _recording(visit, sessions[0])
        await _blocked(visit)
        await visit("bridge", query="?provider=DUKASCOPY", body=dict(venue="FX", symbol="EURUSD", day="2025-07-14"))
