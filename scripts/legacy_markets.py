"""Synthetic desk journeys for the disposable, in-process legacy fixture runner."""

from datetime import date, datetime, timedelta
from unittest.mock import patch


async def exercise(check, stamp):
    from research_backend.app import db, domain
    from research_backend.app.markets import providers

    async def request(path, **kwargs):
        # A distinct label keeps the populated reads separate from the empty profile checks.
        return await check("markets/" + path, **{"label": "synthetic", **kwargs})

    with (
        patch.object(db, "utc_now", return_value=stamp),
        patch.object(domain, "utc_now", return_value=stamp),
        patch.object(providers, "now", return_value=int(datetime.fromisoformat(stamp).timestamp() * 1000)),
    ):
        await _daily(request)
        await _fundamentals(request)
        await _lessons(request)
        await _intraday(request)
        await _registry(request)
        await _investment(request)


async def _daily(request):
    from research_backend.app.markets import daily_store
    from research_backend.app.markets.contracts import Instrument, digest

    # The daily workspace accepts immutable local revisions. Seed one directly
    # to keep the downloader, market feeds and account state out of this test.
    inst = {"venue": "NSE", "symbol": "TCS"}
    days = [date(2025, 1, 1) + timedelta(days=i) for i in range(120)]
    bars = [
        dict(
            date=day.isoformat(),
            open=100 + i,
            close=101 + i,
            high=102 + i,
            low=99 + i,
            volume=10,
            reported_range=None,
            dividend=0,
            split=0,
            factor=1,
        )
        for i, day in enumerate(d for d in days if d.weekday() < 5)
    ]
    series = dict(
        provider="synthetic",
        ticker="TCS",
        currency="INR",
        interval="1d",
        basis="CLOSE",
        start=bars[0]["date"],
        end=bars[-1]["date"],
        bars=bars,
        source_hash=digest(bars),
        missing=[],
        range_flags=0,
        summary="Synthetic session series",
    )
    source = daily_store.save(Instrument(**inst), "HISTORY", "Fixture", series, expected=0)["id"]
    rule = {**inst, "name": "Fixture rule", "expected": 0, "rules": {"fast": 3, "slow": 10}}
    rule_id = (await request("daily/rules", body=rule))["id"]
    await request("daily/rules", body=rule, status=409, label="stale")
    scope = "?venue=NSE&symbol=TCS"
    await request("daily/item/{key}", values={"key": source}, query=scope + "&kind=HISTORY")
    params = dict(**inst, rule_id=rule_id, source=source)
    await request("daily/run", body={**params, "holdout": "2025-03-01"})
    signal = await request("daily/signals", body={**params, "cutoff": "2025-02-03"})
    proposal = dict(**inst, signal=signal["id"], action="PASS", expected=0, thesis="Wait for more evidence")
    plan = await request("daily/plans", body=proposal)
    review = await request("daily/review", body=dict(**inst, plan=plan["id"], use_model=False))
    if review["data"]["action"] != "PASS" or review["data"]["cutoff"] != "2025-02-03":
        raise AssertionError("Review lost the original decision or price cutoff")
    await request("daily/notes", body=dict(**inst, text="Inspect the original closed bars."))
    await request(
        "daily/layout", body=dict(**inst, expected=0, interval="1W", levels=[115], average=2, alert=105, basis="CLOSE")
    )
    await request("daily/chart", query=scope + "&source=" + source + "&cutoff=2025-01-07")
    await request("daily/catalog", query=scope)
    await request("daily/journal", query=scope)
    from research_backend.app.markets import daily_history

    cached = daily_history.History(venue="FX", symbol="EURUSD", start=series["start"], end=series["end"])
    fx = dict(series, provider="yfinance", ticker=cached.ticker, currency="USD")
    reference = daily_store.save(cached, "HISTORY", cached.name, fx, expected=0)
    with patch.object(daily_history, "fetch", side_effect=AssertionError("Unexpected download")):
        history = await request("daily/history", body=cached.model_dump())
        latest = await request("daily/forex/latest", query="?symbol=EURUSD")
        if history["id"] != reference["id"] or latest["id"] != reference["id"]:
            raise AssertionError("Unexpected cached revision")
    active = dict(
        **inst,
        name="Example",
        action="LONG",
        expected=0,
        thesis="Synthetic case",
        entry=100,
        stop=99,
        target=102,
        capital=10000,
        risk=0.1,
    )
    example = await request("daily/plans", body=active, label="paper-example")
    await request("daily/outcomes", body=dict(**inst, plan=example["id"], pnl=0, lesson="Synthetic flat outcome"))

    prices = [
        dict(time=i * 60000, open=p, high=p + 1, low=p - 1, close=p, volume=v)
        for i, (p, v) in enumerate(((10, 2), (12, 3), (11, 4)))
    ]
    studies = [dict(id=k, period=2) for k in ("vwap", "obv", "mfi", "cmf", "profile")]
    await request("indicators/evaluate", body=dict(venue="NSE", bars=prices, volume="trade", studies=studies))


async def _fundamentals(request):
    inst = {"venue": "NSE", "symbol": "TEST"}
    scope = "?venue=NSE&symbol=TEST"
    reference = "https://example.invalid/fixture"
    published = "2025-05-01T10:00:00+05:30"
    fact = dict(**inst, kind="NEWS", title="Fixture annual filing", source=reference, published=published)
    await request("facts", body={"items": [fact]})
    await request("facts", query=scope)
    filing = dict(
        **inst,
        isin="INE000A01001",
        sector="Technology",
        source=reference,
        frequency="ANNUAL",
        scope="CONSOLIDATED",
        published=published,
        period="2025-03-31",
        unit="crore",
        format="csv",
        content="metric,value\nrevenue,400\nnet_income,20\nequity,100\ndebt,100\nshares,500000\neps,5",
    )
    prior = dict(
        filing,
        period="2024-03-31",
        published="2024-05-01T10:00:00+05:30",
        content="metric,value\nrevenue,200\nequity,100",
    )
    confirm = (await request("fundamentals/import", body=prior, label="prior-preview"))["confirm"]
    await request("fundamentals/import", body=dict(prior, confirm=confirm), label="prior")
    preview = await request("fundamentals/import", body=filing, label="preview")
    await request("fundamentals/import", body={**filing, "confirm": preview["confirm"]})
    company = await request("fundamentals/company", query=scope)
    if company["metrics"]["roe"] != 20 or company["order_authority"] is not False:
        raise AssertionError("Unexpected filing calculation or authority")
    for read in ("ratios", "statements"):
        await request("fundamentals/" + read, query=scope)
    selection = dict(venue="NSE", symbols=["TEST"], groups=[[dict(metric="debt_equity", op="<", value=2)]])
    for operation in ("peers", "screen"):
        await request("fundamentals/" + operation, body=selection)
    await request("watchlists", body=dict(**selection, kind="screen", revision=0, name="Fixture screen"))
    await request(
        "fundamentals/scores",
        body=dict(
            venue="NSE",
            symbols=["TEST"],
            kind="score",
            revision=0,
            name="Fixture score",
            rules=[dict(metric="roe", low=0, high=25, weight=100)],
        ),
    )
    await request("watchlists", query="?venue=NSE")
    alert = await request(
        "watchlists/alerts", body=dict(**selection, kind="alert", enabled=False, revision=0, name="Disabled synthetic")
    )
    if alert["enabled"]:
        raise AssertionError("Unexpected watch activation")


async def _lessons(request):
    method = "indicator.sma"
    query = "?id=" + method
    revision = (await request("methods/lesson", query=query))["revision"]
    query += "&revision=" + revision
    await request("methods/indicator-demo", query=query + "&step=1")
    quiz = await request("methods/quiz", query=query)
    if quiz["mode"] != "SYNTHETIC" or quiz["order_authority"] is not False:
        raise AssertionError("Expected an offline quiz")
    await request(
        "methods/quiz",
        body=dict(id=method, revision=revision, choice=0, confidence=4, reasoning="Use closed intervals."),
    )
    note = await request(
        "methods/notes",
        body=dict(method_id=method, method_revision=revision, text="Review the first full average.", tags=["warmup"]),
    )
    await request("methods/notes/{key}", values={"key": note["id"]})
    await request("methods/notes", query="?method_id=" + method)
    path = "methods/practice/"
    prefix = "?case=fx&variant=B&step="
    first = await request(path + "frame", query=prefix + "0")
    step = first["decision_step"]
    frame = await request(path + "frame", query=prefix + str(step), label="decision")
    result = await request(
        path + "submit",
        body=dict(
            command_id="f" * 32,
            case="fx",
            variant="B",
            step=step,
            choice=frame["choices"][0],
            revision=frame["revision"],
            confidence=75,
            reasoning="Inspect the quote first.",
            tags=["Price side"],
        ),
    )
    rewind = await request(path + "history/{key}", query="?step=0", values={"key": result["id"]})
    if rewind["frame"] != first or "response" in rewind:
        raise AssertionError("Practice history changed or revealed a later answer")
    await request(path + "history")


async def _intraday(request):
    start = datetime.fromisoformat("2025-01-06T09:15:00+05:30")
    rows = [f"{(start + timedelta(minutes=i)).isoformat()},100,102,99,101,1000" for i in range(375)]
    imported = await request(
        "history/csv",
        body={
            "venue": "NSE",
            "symbol": "TEST",
            "day": start.date().isoformat(),
            "csv_text": "time,open,high,low,close,volume\n" + "\n".join(rows),
        },
    )
    values = {"key": imported["id"]}
    data = await request("history/{key}", values=values)
    if data["missing"] or len(data["bars"]) != 375:
        raise AssertionError("The fixture should cover the entire regular session")
    exported = await request("history/{key}/candles.csv", values=values)
    if len(exported.splitlines()) != 376 or not exported.startswith(b"time,open,high,low,close,volume"):
        raise AssertionError("Incomplete session export")
    await request("events/{key}", values=values, query="?index=10")
    await request("adjust/{key}", values=values, query="?through=" + str(data["through"]))
    await request("screen", body={"venue": "NSE", "scope": "LOCAL"})


async def _registry(request):
    from research_backend.app.markets import providers

    # Inspect gaps only. No queue, download confirmation or scheduling action.
    await request(
        "archive/coverage",
        body=dict(
            kind="INDIA",
            assets=[dict(venue="NSE", symbol="TEST", isin="INE000A01001")],
            start="2025-02-03",
            end="2025-02-03",
        ),
    )
    day = "2026-02-02"
    now = int(datetime.fromisoformat(day + "T05:00:00+00:00").timestamp() * 1000)
    with patch.object(providers, "now", return_value=now):
        listings = [
            dict(
                venue=venue,
                symbol="ITEM",
                isin="INE000A01003",
                start=day,
                source="https://example.invalid/listing",
                provider_id="12345",
            )
            for venue in ("NSE", "BSE")
        ]
        register = await request("archive/register", body={"listings": listings})
        entries = [
            dict(
                venue=venue,
                symbol="ITEM",
                isin="INE000A01003",
                provider="UPSTOX",
                provider_symbol=venue + "_EQ|INE000A01003",
                tick_size=5,
                lot_size=1,
                quantity_step=1,
                settlement="CASH_T1",
                permitted_use="PAPER",
                order_types=["MARKET"],
                publication_delay_ms=0,
            )
            for venue in ("NSE", "BSE")
        ]
        result = await request(
            "instruments/register", body=dict(day=day, instruments=entries, listings_id=register["id"])
        )
        stored = await request("instruments/{key}", values={"key": result["id"]})
        if result != stored or await request("instruments", query="?day=" + day) != stored:
            raise AssertionError("Pinned and dated instrument declarations disagree")
        quotes = [
            dict(
                identity=i["identity"],
                mapping_version=i["mapping_version"],
                provider=i["provider"],
                provider_symbol=i["provider_symbol"],
                transport="OFFLINE",
                observed_ms=now,
                received_ms=now,
                bid=10000,
                ask=10010,
            )
            for i in stored["instruments"]
        ]
        preview = await request(
            "instruments/eligibility", body=dict(registry_id=stored["id"], at_ms=now, quotes=quotes)
        )
        if preview["order_authority"] is not False or preview["evidence"] != "HYPOTHETICAL":
            raise AssertionError("Instrument preview gained authority")


async def _investment(request):
    from research_backend.app import holdings, invest_example
    from research_backend.app.markets import providers

    # Replay only the bundled illustrative workbook and its synthetic listing records.
    book, study, versions = invest_example.build()
    with patch.object(providers, "now", return_value=holdings._day_end(study.day)):
        example = await request("holdings/example", body=dict(expected_head=None, consent=True, through=8))
        if example["order_authority"] is not False or example["revision"] != 8:
            raise AssertionError("Expected a practice-only book")
        for issuer, records in versions.items():
            entries = [{k: v for k, v in doc.items() if k not in {"id", "received_ms"}} for doc in records]
            await request(
                "company-history/import", label=issuer, body=dict(issuer_id=issuer, permitted=True, records=entries)
            )
        await request("company-history", query="?issuer_id=ALPHA")
        await request("company-history/revisions", query="?issuer_id=ALPHA&key=fy2025")
        head = None
        for event in book.commands.values():
            result = await request(
                "holdings",
                label=event["key"],
                body=dict(
                    portfolio=study.portfolio,
                    expected_head=head,
                    consent=True,
                    event=event,
                ),
            )
            head = result["head"]
        spec = study.model_dump(mode="json") | {"head": head}
        preview = await request("investment/preview", body=spec)
        saved = await request("investment/save", body=dict(study=spec, receipt=preview["receipt"], consent=True))
        loaded = await request("investment/journal", query="?portfolio=" + study.portfolio + "&key=" + saved["id"])
        after = await request("holdings", query="?portfolio=" + study.portfolio)
        if saved != loaded or after["head"] != head or after["order_authority"] is not False:
            raise AssertionError("An illustrative proposal must preserve its inputs and book")
