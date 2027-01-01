"""Read back sealed research receipts in disposable storage. No workers or execution authority."""

import os
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx


def _trial():
    from research_backend.app import (
        candidate_example,
        candidate_trials,
        paper_goals,
        paper_orders,
        paper_session,
        shadow_plan,
    )
    from research_backend.app.markets.contracts import digest

    # Use the public example's price path with a stable issuer and a closed observation.
    close = int(datetime(2025, 2, 4, 5, 7, tzinfo=UTC).timestamp() * 1000)
    with patch.object(candidate_example, "CLOSE", close):
        sample = candidate_example.sample("INDIA")
    cut = sample["cut"]
    data = cut["assessment"]
    at = data["at_ms"]
    item = cut["item"]
    issuer = "INE000A01005"
    identity = digest([item["venue"], issuer])
    item["identity"] = data["primary"]["identity"] = identity
    cut["pin"] = digest([item, data])
    lane = paper_orders.Lane(identity=identity, quantity=10, stop_ticks=20, target_ticks=60, max_spread_ticks=3)
    stream = dict(
        stream_id=digest("closed"),
        source_id=digest("synthetic"),
        checkpoint=digest("missing-tape"),
        revision=digest("revision"),
        generation=1,
        seq=1,
        quote_seq=1,
        published_ms=at,
        cursor=at,
    )
    sample.update(
        issuer=issuer,
        parent=digest(["M1_V1", "INDIA", issuer, close]),
        scale=100,
        registry=digest("registry"),
        mapping=digest("mapping"),
        lane=lane.model_dump(),
        session=paper_goals.session_id(item, at),
        end_ms=at + 3600000,
        status="BLOCKED",
        reason="ATTEMPT_LIMIT",
        reservation=None,
        occupied=[],
        max_slots=1,
        latency_ms=250,
        expiry_ms=30000,
        cutoff_before_ms=300000,
        close_before_ms=60000,
        review_ms=close,
        stream=stream,
    )
    sample["shadow"] = shadow_plan.freeze(sample, item, lane)
    return candidate_trials.evaluate(
        sample, None, digest(["closed", cut["pin"]]), paper_session.SUPERVISED[1], candidate_trials.implementation()
    )


def _seal():
    from research_backend.app import (
        agent_points,
        agent_rank,
        candidate_trials,
        db,
        paper_goals,
        shadow_review,
        walk_points,
        walk_review,
    )
    from research_backend.app import study_evidence as store
    from research_backend.app.markets.contracts import digest

    trial = _trial()
    challenger = walk_points.challenger(trial)
    sample = trial["sample"]
    item = sample["cut"]["item"]
    at = sample["cut"]["assessment"]["at_ms"]
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        key = store.append(conn, candidate_trials.KIND, at, trial)
        ranking = agent_rank.compute([(trial, [])], recorded=at + 1, code=agent_rank.implementation())
        rank = store.append(conn, agent_rank.KIND, at + 1, dict(ranking, trial_keys=[key]))
        # The closed assessment has no later quote tape. This cannot establish a profit or loss.
        finish = sample["shadow"]["deadline_ms"] + 1
        outcome = shadow_review._resolve(conn, key, trial, finish)
        shadow = store.append(conn, shadow_review.KIND, finish, outcome)

        # An abandoned protocol can be read, but cannot establish validated forward performance.
        review = walk_review
        plan = dict(
            mode="FORWARD",
            order_authority=False,
            promotion_authority=False,
            registered_ms=finish,
            session=paper_goals.session_id(item, finish),
            identity=item["identity"],
            venue=item["venue"],
            symbol=item["symbol"],
            account=trial["account"],
            issuer=sample["issuer"],
            challenger=challenger,
            signature=agent_points.signature(trial),
            terms=digest(sample["lane"]),
            implementation=review.implementation(),
            settings=digest("synthetic-settings"),
            controls=1,
            policy=review.walk.policy(),
            trials=review.TRIALS,
            sessions=review.SESSIONS,
            cap=review.CAP,
            bucket_ms=agent_points.BUCKET_MS,
            previous=None,
        )
        pin = store.append(conn, review.REGISTER, finish, plan)
        doc = review._finish(conn, pin, plan, None, "POLICY_CHANGED")
        walk = store.append(conn, review.KIND, doc["at_ms"], doc)
        store.point(conn, review.KIND + pin, walk)
    return {"candidates": key, "selection": rank, "shadow": shadow, "walk": walk}, sample


async def _studies(visit):
    keys, sample = _seal()
    docs = {}
    for route, key in keys.items():
        listing = await visit(route)
        assert key in {row["id"] for row in listing["items"]} and not listing["order_authority"]
        docs[route] = await visit(route + "/{key}", values=dict(key=key))
        assert docs[route]["order_authority"] is False
    candidate, rank, shadow, walk = (docs[k] for k in ("candidates", "selection", "shadow", "walk"))
    assert candidate["matched"] and len(candidate["result"]["trials"]) == 13
    assert rank["matched"] and not rank["verdict"]["selected"] and rank["verdict"]["reason"] == "ABSTAIN"
    assert shadow["source"] == keys["candidates"] and shadow["status"] == "UNKNOWN"
    assert shadow["actual"]["status"] == "NO_LINKED_RESERVATION" and not shadow["actual"]["fills"]
    assert walk["matched"] is None and not walk["promotion_authority"] and walk["report"]["reason"] == "POLICY_CHANGED"
    chart = await visit("agents/chart/{key}", values=dict(key=keys["candidates"]))
    data = sample["cut"]["assessment"]
    expected = [dict(time=b["start_ms"], **{k: v / sample["scale"] for k, v in b["bid"].items()}) for b in data["bars"]]
    assert chart["bars"] == expected and chart["at"] == data["at_ms"] and not chart["order_authority"]
    for stream in ("trial", "rank", "shadow", "walk"):
        feed = await visit("agents", query="?stream=" + stream, label="cases-" + stream)
        assert feed["events"] and not feed["order_authority"]
        assert all("stream_id" not in event and "account" not in event for event in feed["events"])
    await visit("selection/{key}", values=dict(key=keys["shadow"]), status=404, label="wrong-kind")


async def _model(visit, now):
    from research_backend.app import agent_model, config
    from research_backend.app.markets import history, providers
    from research_backend.app.markets.contracts import Session, canonical, digest

    # Flat bid-only tapes make a complete five-frame replay without a model decision.
    days = ("2025-01-10", "2025-01-13")
    sessions = []
    for day in days:
        spec = Session(venue="FX", symbol="EURUSD", day=day)
        start, end = [int(t.timestamp() * 1000) for t in spec.bounds]
        bars = [[t, 110000, 110001, 109999, 110000, 0] for t in range(start, end, 60000)]
        sessions.append(history.publish(spec, "MT5", "BID", "synthetic", bars, end))
    prior, session = sessions
    context = dict(session=session["id"], previous=prior["id"], daily=[[prior["day"], 110000, 110001, 109999, 110000]])
    path = config.MARKET_DIR / "replay-context" / (session["id"] + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical(dict(context, digest=digest(context))), encoding="utf8")
    body = dict(scope="FX", day=session["day"])
    with (
        patch.object(agent_model, "time", SimpleNamespace(time_ns=lambda: now * 1000000)),
        patch.object(providers, "env", side_effect=lambda key: "synthetic" if key == "OLLAMA_MODEL" else ""),
        patch.object(httpx.Client, "send", side_effect=AssertionError("Unexpected model request")),
    ):
        await visit("agents/model-replay", body=dict(**body, provider="openai"), status=403, label="no-consent")
        report = await visit("agents/model-replay", body=dict(**body, provider="ollama"))
        assert not report["order_authority"] and list(report["schedules"]) == [session["id"]]
        assert report["schedules"][session["id"]]["decisions"] == []
        result = await visit("agents/replay", query="?day=" + session["day"] + "&model_scope=FX")
        assert result["saved_model"] == report and result["previous_model"] is None


def _closed_day(day, symbols, rules):
    """Replay historical decision clocks in memory. Persist only a stopped tape and settled book."""
    from research_backend.app import db
    from research_backend.app.markets import forward, portfolio
    from research_backend.app.markets.contracts import Session, canonical, digest

    spec = Session(venue="BSE", symbol=symbols[0], day=day)
    opening, end = [int(t.timestamp() * 1000) for t in spec.bounds]
    tape = digest(["tape", day])[:32]
    account = digest(["book", day])[:32]
    state = dict(
        venue="BSE",
        book=portfolio.new(rules),
        lanes={},
        ignored=0,
        version=5,
        opening=opening,
        start=opening,
        end=end,
        segments=[[opening, end]],
        matching_version=None,
    )
    initial = canonical(state)
    quotes, decisions, batches = [], [], []
    # One-minute observations, plus the next eligible quote after the range break.
    for minute, stamp in enumerate(range(opening, end, 60000)):
        price = 10000 if minute < 11 else 10050 if minute <= 12 else 9900
        volume = 100 * (minute + 1) + 200 * (minute >= 11)
        for offset in (0, 1000) if minute == 12 else (0,):
            ms = stamp + offset
            lease = dict(state="RUNNING", started=opening, deadline=end, heartbeat=ms)
            first = len(quotes) + 1
            for symbol in symbols:
                seq = len(quotes) + 1
                observation = dict(
                    session=tape,
                    seq=seq,
                    symbol=symbol,
                    observed=ms,
                    received=ms,
                    bid=price - 5,
                    ask=price + 5,
                    last=price,
                    volume=volume,
                    quality="OBSERVED",
                )
                reason = forward.apply(state, rules, dict(observation, transport=None), ms, lease)
                quotes.append(observation)
                decisions.append((account, tape, seq, ms, reason))
            batches.append(
                (account, tape, first, len(quotes), canonical(lease), initial if first == 1 else None, digest(state))
            )
    assert not state["ignored"] and not state["book"]["positions"]
    assert len(state["book"]["closed"]) == len(symbols) and state["book"]["day_net"] < 0
    with db.transaction() as conn:
        conn.execute(
            """INSERT INTO market_capture(id,venue,provider,symbols,started,deadline,heartbeat,state,observations,ended)
                        VALUES(?,'BSE','SYNTHETIC',?,?,?,?,'STOPPED',?,?)""",
            (tape, canonical(symbols), opening, end, end, len(quotes), end),
        )
        conn.execute(
            "INSERT INTO desk_forward VALUES(?,?,?,?,?,?,'COMPLETE',?)",
            (account, tape, canonical(rules.model_dump()), canonical(state), len(quotes), opening - 1000, end),
        )
        conn.executemany(
            """INSERT INTO market_quote VALUES(
            :session,:seq,:symbol,:observed,:received,:bid,:ask,:last,:volume,:quality)""",
            quotes,
        )
        conn.executemany("INSERT INTO paper_evaluation VALUES(?,?,?,?,?)", decisions)
        conn.executemany("INSERT INTO paper_batch VALUES(?,?,?,?,?,?,?)", batches)


async def _drift(visit):
    from research_backend.app import db
    from research_backend.app.markets import history, portfolio
    from research_backend.app.markets.contracts import Session

    symbols = [f"DRIFT{i}" for i in range(6)]
    rules = portfolio.Rules(
        capital=100000,
        risk=50,
        daily_loss=150,
        stop=50,
        reward=2,
        slots=len(symbols),
        slip=5,
        window=10,
        volume_pct=120,
        side="BUY",
    )
    # One development day and five held-out days, followed by five disjoint closed tapes.
    ids = []
    for d in (5, 8, 9, 10, 11, 12):
        for symbol in symbols:
            spec = Session(venue="BSE", symbol=symbol, day=f"2021-02-{d:02}")
            opening, end = [int(t.timestamp() * 1000) for t in spec.bounds]
            bars = [[t, 10000, 10005, 9995, 10000, 100] for t in range(opening, end, 60000)]
            bars[11][2:] = [10050, 9995, 10050, 300]
            bars[12][1:5] = [10050, 10200, 10050, 10200]
            ids.append(history.publish(spec, "SYNTHETIC", "TRADE", "fixture", bars, end)["id"])
    report = await visit("portfolio", body=dict(ids=ids, rules=rules.model_dump(), holdout="2021-02-08"))
    assert report["periods"]["holdout"]["summary"]["trades"] == 30
    for d in range(15, 20):
        _closed_day(f"2021-02-{d}", symbols, rules)
    query = "?venue=BSE"
    rows = await visit("drift", query=query)
    (item,) = [r for r in rows if r.get("baseline") == report["id"] and r["status"] == "DETERIORATION"]
    assert item["trades"] == 30 and not item["acknowledged"] and item["eligibility"] == "DEMOTED"
    key = item["alert"]
    result = await visit("drift/{key}/ack", values=dict(key=key), query=query, body={})
    assert result == dict(alert=key, acknowledged=True)
    updated = await visit("drift", query=query, label="acknowledged")
    assert [r for r in updated if r.get("alert") == key] == [dict(item, acknowledged=True)]
    assert db.one("SELECT id FROM drift_ack WHERE id=?", (key,))


async def exercise(check, stamp):
    from research_backend.app import config, db
    from research_backend.app.markets import providers

    async def visit(route, **kwargs):
        return await check("markets/" + route, **{"label": "cases", **kwargs})

    root = Path(os.environ["TRADEFORGE_STORAGE"]).resolve(strict=True)
    if not all(p.resolve().is_relative_to(root) for p in (db.DATABASE, config.MARKET_DIR)):
        raise RuntimeError("Case fixtures escaped isolated storage")
    now = int(datetime.fromisoformat(stamp).timestamp() * 1000)
    with (
        patch.object(db, "utc_now", return_value=stamp),
        patch.object(providers, "now", return_value=now),
        patch.object(providers, "env", return_value=""),
    ):
        await _studies(visit)
        await _model(visit, now)
        await _drift(visit)
        await visit(
            "drift/{key}/ack", values=dict(key="a" * 64), query="?venue=NSE", body={}, status=409, label="stale"
        )
