"""Small deterministic boundary tests. Actual market replay lives in the public CI job."""

import pytest
from fastapi import HTTPException
from test_company_history import ISIN, LISTING, MEMBER, SOURCE, submit
from test_company_history import api as cash_api  # noqa: F401

from research_backend.app import agent_charges, agent_pairs, agent_participation, db
from research_backend.app.markets import history, research_inputs, research_routes
from research_backend.app.markets import research_lab as lab
from research_backend.app.markets.contracts import Session


@pytest.fixture
def api(cash_api):  # noqa: F811
    return cash_api


ROOT = "/api/markets/research-lab"
DAYS = ["2025-01-06", "2025-01-07", "2025-01-08", "2025-01-09", "2025-01-10", "2025-01-13"]


def session(day, provider="UPSTOX", index=False):
    spec = Session(venue="NSE", symbol="TEST" if not index else "SECTOR", day=day)
    start, end = [int(t.timestamp() * 1000) for t in spec.bounds]
    bars = [[t, 10000, 10010, 9990, 10000, 10000] for t in range(start, end, 60000)]
    if not index:
        bars[29][2:5] = [10200, 9990, 10150]
        bars[59][2:5] = [10010, 9700, 9800]
        for i in (29, 59):
            bars[i][5] *= 5
    src = (
        ("NSE_EQ|" + ISIN if provider == "UPSTOX" else "M1")
        if not index
        else {"sector": "Technology", "index": MEMBER["index"], "reference": SOURCE["source"]}
    )
    return history.publish(spec, provider, "INDEX" if index else "TRADE", src, bars, end)


def identity(api):
    submit(
        api,
        LISTING,
        MEMBER,
        dict(SOURCE, key="sector", kind="SECTOR", sector="Technology", start="2025-01-01"),
    )


@pytest.mark.parametrize("provider", ["UPSTOX", "KITE_NSE"])
def test_broker_evidence_requires_dated_matching_sector_and_five_days(api, provider):
    identity(api)
    current = session(DAYS[-1], provider)
    assert agent_participation.context(current) is None
    for day in DAYS[:-1]:
        session(day, provider)
    assert agent_participation.context(current) is None
    session(DAYS[-1], provider, True)
    name, prices, volumes = agent_participation.context(current)
    assert name == MEMBER["index"] and len(prices) == 375 and len(volumes) == 5
    prior, daily = agent_pairs._context(current)
    assert prior["day"] == DAYS[-2] and daily["week"] == (10000, 10200, 9700, 10000)
    assert research_inputs.issuer_at("NSE", "TEST", current["day"], current["start"]) is None
    assert agent_participation.context(dict(current, source="wrong")) is None


def test_weekly_context_stops_at_a_closed_monday(api):
    from research_backend.app.markets import calendar

    identity(api)
    calendar.save(calendar.Override(venue="NSE", day=DAYS[0], closed=True, reference="test closure"))
    for day in DAYS[1:]:
        current = session(day)
    # A four-session week is complete. Participation still needs five observations.
    assert research_inputs.prior_sessions(current) == []
    prior, candles = agent_pairs._context(current)
    assert prior["day"] == DAYS[-2]
    assert candles["week"] == (10000, 10200, 9700, 10000)
    session("2025-01-03")
    assert len(research_inputs.prior_sessions(current)) == 5
    assert len(research_inputs.prior_sessions(current, previous_week=True)) == 4


def test_participation_matches_wall_clock_and_rechecks_calendar(api):
    from research_backend.app.markets import calendar

    identity(api)
    late = calendar.Override(venue="NSE", day=DAYS[0], closed=False, start="10:15", reference="late open")
    calendar.save(late)
    for day in DAYS:
        current = session(day)
    session(DAYS[-1], index=True)
    _, _, volumes = agent_participation.context(current)
    assert min(volumes[-1]) == 60 * lab.MINUTE
    calendar.save(late.model_copy(update={"start": "09:15"}))
    assert agent_participation.context(current) is None
    assert agent_pairs._context(current) == (None, {})


def test_prior_sessions_use_only_the_reviewed_revision(api):
    from research_backend.app.markets import disputes

    for day in DAYS:
        current = session(day)
    original = session(DAYS[0])
    bars = original["bars"]
    bars[0][5] += 1
    spec = Session(venue="NSE", symbol="TEST", day=DAYS[0])
    history.publish(spec, "UPSTOX", "TRADE", original["source"], bars, original["end"])
    assert research_inputs.prior_sessions(current) == []
    with db.transaction() as conn:
        disputes.select(conn, original["id"], "reviewer", "Verified original", current["end"])
    prior = research_inputs.prior_sessions(current)
    assert len(prior) == 5 and prior[-1]["id"] == original["id"]


def test_gap_and_lookahead(api):
    bars = session(DAYS[0])["bars"]
    before = lab.features(bars, 30)
    bars[30][4] = 1
    assert before == lab.features(bars, 30) and before["side"] == "BUY"
    bars[12][0] += 60000
    with pytest.raises(HTTPException):
        lab.features(bars, 30)


def test_sides_rejections_and_integrity(api):
    identity(api)
    session(DAYS[0])
    query = {"venue": "NSE", "symbols": ["TEST"], "provider": "UPSTOX", "start": DAYS[0], "end": DAYS[0]}
    assert api.post(ROOT, json={**query, "order_authority": True}).status_code == 422
    assert api.post(ROOT, json={**query, "short_eligible": ["OTHER"]}).status_code == 422
    preview = api.post(ROOT + "/preview", json=query).json()
    assert preview["saved"] is False and preview["order_authority"] is False
    assert not api.get(ROOT + "?venue=NSE").json()["runs"]
    long = api.post(ROOT, json=query).json()
    assert preview["summary"] == long["summary"]
    assert long["summary"]["sides"]["SELL"]["count"] == 0
    assert long["summary"]["missed"]["Short simulation disabled"]["count"] == 1
    query.update(short_eligible=["TEST"])
    first = api.post(ROOT, json=query).json()
    assert api.post(ROOT, json=query).json() == first
    assert first["order_authority"] is False and first["promotion"] == "BLOCKED"
    assert api.get(ROOT + "?venue=NSE").json()["inventory"][0]["sessions"] == 1
    url = ROOT + "/NSE/" + first["id"]
    details = api.get(url).json()
    assert details["verification"] is None
    window = api.get(url + "/window?offset=0").json()
    assert len(window["bars"]) == 30 and window["bars"][-1][0] + 60000 == window["cutoff"]
    assert api.get(url + "/window?offset=-1").status_code == 422
    assert "No positive net edge" in details["risk"]["blockers"]
    buy, sell = [r for r in details["rows"] if r.get("trade")]
    assert buy["trade"]["entry_ms"] == buy["signal"]["at"] + 60000
    assert sell["trade"]["side"] == "SELL" and sell["trade"]["net"] < 0
    assert api.get(url + "?offset=-1").status_code == 422
    assert api.get(url.replace("NSE", "BSE")).status_code == 404
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO desk_report VALUES(?,?,?,?)", ("0" * 64, research_routes.RUN + "NSE", 1, "{}")
        )
    assert api.get(ROOT + "/NSE/" + "0" * 64).status_code == 409


def test_sell_costs_and_concentration():
    assert lab.price_trade("NSE", "SELL", 10, 10200, 10000, 3)["fees"] == agent_charges.india(
        "NSE", 100030, 101960
    )
    spec = lab.Study(venue="NSE", symbols=["TEST"], provider="UPSTOX", start=DAYS[0], end=DAYS[0])
    rows = [
        {"reason": None, "sector": "IT", "symbol": x, "signal": {"close": 10000, "break_bp": 1}}
        for x in ("B", "A")
    ]
    lab.allocate(rows, spec, 0)
    assert rows[0]["reason"] == "Portfolio concentration" and rows[1]["reason"] is None
    lab.allocate(rows, spec, -spec.capital_paise // 100)
    assert rows[1]["reason"] == "Daily loss limit"


def test_shared_closing_time_and_missing_fee_window(api):
    trades = [
        {"net": n, "stressed": n - 1, "exit_ms": minute} for minute, n in [(1, -500), (1, 600), (2, -40)]
    ]
    assert lab.stats(trades)["drawdown"] == 40
    session(DAYS[0])
    tariff = {
        "venue": "NSE",
        "start": DAYS[1],
        "end": DAYS[2],
        "reference": "https://example.org/fees",
        "brokerage": 3000,
        "cap": 2000,
        "exchange": 300,
        "sebi": 10,
        "stamp": 300,
        "stt": 2500,
        "gst": 18,
    }
    spec = {
        "provider": "UPSTOX",
        "venue": "NSE",
        "symbols": ["TEST"],
        "start": DAYS[0],
        "end": DAYS[0],
        "tariffs": [tariff],
        "trials": 3,
    }
    assert api.post(ROOT, json=spec).status_code == 409
    tariff["start"] = DAYS[0]
    assert api.post(ROOT, json=spec).json()["risk"]["sign_test"]["trials"] == 3


def test_corporate_action_rejects_cross_event_warmup(api):
    identity(api)
    from test_company_history import ACTION

    submit(api, dict(ACTION, ex_date=DAYS[2], record_date=DAYS[3]))
    for day in DAYS:
        current = session(day)
    assert research_inputs.broker_history(current)[1] == []


def test_future_event_cannot_reach_research_brief(tmp_path, monkeypatch):
    from research_backend.app.markets import store

    monkeypatch.setattr(db, "DATABASE", tmp_path / "research.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
    from research_backend.app.markets import intelligence

    now = 1000000
    # Exercise the publication and receipt predicates together on either side of a cutoff.
    for known, received in [(now - 5, now - 2), (now + 1, now + 2), (now - 2, now + 1)]:
        from research_backend.app.markets.contracts import canonical, digest

        body = {
            "venue": "NSE",
            "symbol": "TEST",
            "kind": "NEWS",
            "title": str(known),
            "source": "https://example.org/news",
            "published": "1970-01-01T00:16:40Z",
        }
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO desk_fact(id,venue,symbol,kind,known,received,payload) VALUES(?,?,?,?,?,?,?)",
                (digest(body), "NSE", "TEST", "NEWS", known, received, canonical(body)),
            )
    assert len(intelligence.facts("NSE", now)) == 1
    assert lab.desk("NSE", ["TEST"], now)["companies"]["TEST"]["news"][0]["title"] == str(now - 5)
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) FROM desk_fact").fetchone()[0] == 3
