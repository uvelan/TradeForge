"""Offline paper accounting and restart checks. No broker sessions or portfolios."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from research_backend.app import db, holdings
from research_backend.app.markets import calendar, company_history, providers, routes, store

ROOT = "/api/markets/holdings"
NOW = int(datetime(2026, 2, 10, tzinfo=UTC).timestamp()*1000)
ISIN = "INE000A01001"
ASSET = dict(venue="NSE", symbol="ACME")
BAR = dict(ASSET, open=105, low=100, high=120, close=115)
BUY = dict(ASSET, isin=ISIN, period="D1", side="BUY", quantity=4, limit=110)
INVEST = dict(BUY, horizon="INVEST", review_date="2026-02-02")
SWING = dict(BUY, horizon="SWING", stop=99, max_sessions=2)
SOURCE = dict(source="https://example.org/listing", published="2025-01-01T09:00:00+05:30")
LISTING = dict(SOURCE, **ASSET, kind="LISTING", key="nse", isin=ISIN, start="2025-01-01")
DIV = dict(SOURCE, kind="ACTION", key="div", isin=ISIN, action="DIVIDEND", cash_paise=10,
           ex_date="2026-01-23", record_date="2026-01-27", payment_date="2026-01-28")


@pytest.fixture(autouse=True)
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(db, "DATABASE", tmp_path / "holdings.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
    for attr in ("env", "client", "read"):
        monkeypatch.setattr(providers, attr, lambda *args: pytest.fail("Unexpected provider access"))
    monkeypatch.setattr(providers, "now", lambda: NOW)
    yield
    for table in ("market_ticket", "market_ticket_event", "market_capture", "desk_forward",
                  "market_quote", "paper_audit", "desk_fact"):
        assert db.rows(f"SELECT * FROM {table}") == []
    assert not db.rows("SELECT id FROM desk_report WHERE kind LIKE 'EVENT_V1/%'")


def post(kind, day, key=None, **values):
    book = holdings.current("user")
    event = dict(kind=kind, day=f"2026-01-{day}", key=key or f"step{book['revision']}", **values)
    request = holdings.Apply(portfolio="user", expected_head=book["head"], consent=True, event=event)
    result = holdings.apply(request)
    assert result == holdings.current("user")
    return result


def start(*, inr=10000, usd=0):
    return post("OPEN", 21, inr=inr, usd=usd)


def test_preview_is_pure_and_practice_pins_every_restart_and_amendment():
    sample = holdings.example()
    assert sample["revision"] == 25 and sample["preview"] and not sample["order_authority"]
    assert not db.rows("SELECT id FROM desk_report")
    assert holdings.current()["revision"] == 0
    first = holdings.Example(expected_head=None, consent=True, through=8)
    eight = holdings.save_example(first)
    assert eight["orders"][0]["due"] == "2026-01-27"
    assert holdings.save_example(first) == eight == holdings.current()
    with pytest.raises(HTTPException):
        holdings.save_example(holdings.Example(expected_head=None, consent=True, through=10))
    saved = holdings.save_example(holdings.Example(expected_head=eight["head"], consent=True, through=25))
    assert saved == holdings.current() == holdings.save_example(first) == dict(sample, preview=False)
    for n in range(26):
        assert holdings.current(through=n) == dict(holdings.example(n), preview=False)
    assert holdings.current(through=2)["cash"][0]["reserved"] == 100203
    early = holdings.current(through=3)["positions"][0]
    assert (early["mark"], early["adjusted_close"], early["unrealized"]) == (10400, 5000, 3997)
    assert holdings.current(through=7)["cash"][1]["reserved"] == 9
    assert [p["quantity"] for p in holdings.current(through=14)["positions"]] == [30, 4]
    for n, price in ((10, 107000), (15, 5400)):
        effect = sample["history"][n-1]
        assert (effect["reason"], effect["price"]) == ("STOP_GAP", price)
    partial = holdings.current(through=18)
    sale = partial["history"][-1]
    assert (sale["reason"], sale["amount"], sale["basis"]) == ("PARTIAL_SALE", 41997, 35001)
    assert sorted(u["amount"] for u in partial["unsettled"]) == [300, 41997]
    assert holdings.current(through=19)["cash"][0]["unsettled"] == 360
    assert sample["filings"][0]["replaces"] == partial["filings"][0]["receipt"]
    assert holdings.current(through=24)["positions"][0]["unrealized"] == 27196
    inr, usd = saved["cash"]
    assert (inr["balance"], inr["realized"], inr["dividends"], inr["fees"]) == (2716146, 5790, 360, 14)
    assert (usd["balance"], usd["realized"], usd["financing"], usd["fees"]) == (486967, -3019, -9, 14)
    p, = saved["positions"]
    assert (p["symbol"], p["status"], p["quantity"], p["cost"]) == ("ACME2", "DELISTED", 46, 120004)
    assert p["average_cost"] == {"numerator":60002, "denominator":23}
    assert p["mark"] is p["unrealized"] is inr["unrealized"] is None
    assert [(l["quantity"], l["cost"], l["raw_price"]) for l in p["lots"]] == [(26,65002,10000), (20,55002,11000)]
    assert p["review_due"] and saved["actions"][-2]["entitled"] == 23


def test_local_guards_validation_and_authority():
    app = FastAPI()
    app.include_router(routes.router)
    origin = "http://127.0.0.1:4180"
    with TestClient(app, base_url=origin, client=("127.0.0.1", 1000), headers={"Origin":origin}) as api:
        payload = dict(consent=True, expected_head=None, portfolio="book",
                       event=dict(kind="OPEN", key="fund", day="2026-01-21", inr=10000, usd=0))
        assert api.post(ROOT, headers={"Origin":"https://example.org"}, json=payload).status_code == 403
        for error in (dict(portfolio="practice"), dict(portfolio=" book"), dict(consent=False),
                      dict(portfolio="book/../../private"), dict(event=dict(payload["event"], inr=1.5)),
                      dict(event=dict(payload["event"], secret="sensitive"))):
            result = api.post(ROOT, json=dict(payload, **error))
            assert result.status_code == 422 and "sensitive" not in result.text
        assert api.get(ROOT + "/example").json()["total"] == 25
        assert api.post(ROOT + "/example", json=dict(consent=True, expected_head=None, through=1)).status_code == 200
        result = api.post(ROOT, json=payload)
        assert result.status_code == 200 and result.headers["Cache-Control"] == "no-store"
        assert api.get(ROOT, params=dict(portfolio="book")).json() == result.json()
        assert result.json()["mode"] == "PAPER" and not result.json()["order_authority"]
        assert api.get(ROOT, params=dict(portfolio="book", through=2)).status_code == 409


def test_concurrent_saves_conflicts_and_corrupt_pointer_fail_closed():
    root = start()
    def attempt(key):
        request = holdings.Apply(portfolio="user", consent=True, expected_head=root["head"],
                                 event=dict(kind="SIGNAL", key=key, day="2026-01-21", **INVEST))
        try:
            return holdings.apply(request)["head"]
        except HTTPException as exc:
            assert exc.status_code == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(attempt, ("first", "other")))
    assert replies.count(None) == 1
    winner = "first" if replies[0] else "other"
    assert attempt(winner) == holdings.current("user")["head"]
    with pytest.raises(HTTPException, match="Conflicting"):
        post("SIGNAL", 21, key=winner, **dict(INVEST, fee=1))
    with db.transaction() as conn:
        conn.execute("UPDATE desk_policy SET payload=? WHERE key='HOLDINGS_V1/user'", (root["head"],))
    with pytest.raises(HTTPException, match="integrity"):
        holdings.current("user", through=1)
    with pytest.raises(HTTPException, match="integrity"):
        holdings.apply(holdings.Apply(portfolio="user", expected_head=None, consent=True,
                                      event=dict(kind="ADVANCE", key="new", day="2026-01-22")))


def test_pinned_due_day_and_cross_horizon_sequence():
    start()
    post("SIGNAL", 21, **SWING)
    with pytest.raises(HTTPException, match="opening session"):
        post("SIGNAL", 22, **INVEST)
    post("SESSION", 22, **BAR)
    for signal in (INVEST, dict(BUY, side="SELL", horizon="SWING")):
        with pytest.raises(HTTPException, match="opening session"):
            post("SIGNAL", 23, **signal)
    with pytest.raises(HTTPException, match="missing swing"):
        post("ADVANCE", 24)
    calendar.save(calendar.Override(venue="NSE", day="2026-01-23", closed=True, reference="test"))
    held = post("SESSION", 23, **BAR)
    assert held["positions"][0]["next_day"] == "2026-01-27"
    sale = post("SESSION", 27, **BAR)
    assert sale["history"][-1]["reason"] == "TIME_EXIT"
    assert sale["cash"][0]["unsettled"] == 420
    assert post("ADVANCE", 28)["cash"][0]["balance"] == 10000


@pytest.mark.parametrize("update,reason,price", [
    ({"event_risk":True}, "EVENT_EXIT", 115), ({"low":103}, "STOP", 105),
    ({"open":102, "low":100}, "STOP_GAP", 102)])
def test_trailing_protection_uses_only_prior_close(update, reason, price):
    start()
    post("SIGNAL", 21, **dict(SWING, trail=10))
    first = post("SESSION", 22, **BAR)
    assert first["positions"][0]["stop"] == 105
    out = post("SESSION", 23, **(dict(BAR, open=115, low=110) | update))
    assert not out["positions"]
    assert (out["history"][-1]["reason"], out["history"][-1]["price"]) == (reason,price)


def test_order_boundaries_missed_open_limit_event_and_cancel():
    start(inr=445)
    with pytest.raises(HTTPException):
        post("SIGNAL", 21, **dict(INVEST, period="W1"))
    with pytest.raises(HTTPException):
        post("SIGNAL", 21, **dict(INVEST, fee=6))
    assert post("SIGNAL", 21, **dict(INVEST, fee=5))["cash"][0]["available"] == 0
    with pytest.raises(HTTPException):
        post("CONVERT", 21, source="INR", amount=100, rate_num=83, rate_den=1)
    assert post("CANCEL", 21, **ASSET, horizon="INVEST")["cash"][0]["reserved"] == 0
    post("SIGNAL", 21, **INVEST)
    assert post("SESSION", 22, **dict(BAR, open=111))["history"][-1]["reason"] == "LIMIT_MISSED"
    post("SIGNAL", 22, **INVEST)
    risk = post("SESSION", 23, **BAR, event_risk=True)
    assert not risk["positions"] and risk["history"][-1]["reason"] == "EVENT_RISK"
    with pytest.raises(HTTPException, match="holiday"):
        post("SIGNAL", 26, **INVEST)
    with pytest.raises(HTTPException, match="Earlier"):
        post("ADVANCE", 21)


def test_fx_requires_supported_carry_and_records_signed_conversion():
    start(usd=100000)
    fx = dict(venue="FX", symbol="EURUSD")
    signal = dict(fx, horizon="SWING", period="D1", side="BUY", quantity=1000, limit=100000,
                  stop=95000, max_sessions=2, financing_per_day=-10)
    for error in (dict(financing_per_day=None), dict(quantity=999), dict(symbol="USDJPY"),
                  dict(horizon="INVEST")):
        with pytest.raises(ValidationError):
            post("SIGNAL", 21, **dict(signal, **error))
    post("SIGNAL", 21, **signal)
    bar = dict(fx, open=99990, ask=100000, low=98000, high=101000, close=99950)
    with pytest.raises(ValidationError):
        post("SESSION", 22, **dict(bar, ask=99980))
    limit = post("SESSION", 22, **bar)
    assert [e["reason"] for e in limit["history"][-1]["effects"]] == ["BUY_FILLED","CARRY_LIMIT"]
    assert limit["cash"][1]["balance"] == 99950 and not limit["positions"]
    converted = post("CONVERT", 22, source="INR", amount=999, rate_num=83, rate_den=1, fee=2)
    assert [c["exchanged"] for c in converted["cash"]] == [-1001, 12]
    assert converted["cash"][0]["fees"] == 2


def test_corrected_split_keeps_original_stop_and_historical_raw_fill():
    start()
    post("SIGNAL", 21, **SWING)
    post("SESSION", 22, **BAR)
    terms = dict(ASSET, action="SPLIT", action_id="split", ex_date="2026-01-23", old_units=1)
    initial = post("ACTION", 23, **terms, new_units=2)
    assert initial["positions"][0]["stop"] == 50
    pin = initial["actions"][0]["ref"]
    fixed = post("ACTION", 23, **terms, replaces=pin, new_units=3)
    p, = fixed["positions"]
    assert (p["quantity"], p["cost"], p["stop"], p["lots"][0]["raw_price"]) == (12,420,33,105)
    assert p["unrealized"] is None
    with pytest.raises(HTTPException, match="stale"):
        post("ACTION", 23, **terms, replaces=pin, new_units=4)
    held = post("SESSION", 23, **ASSET, open=35, high=40, low=34, close=36)
    assert held["positions"][0]["quantity"] == 12
    frozen = post("ACTION", 23, **terms, replaces=fixed["actions"][0]["ref"], new_units=4)
    assert frozen["positions"][0]["status"] == "RESTATEMENT_REQUIRED"
    assert frozen["positions"][0]["quantity"] == 12


def test_entitlement_survives_sale_and_paid_correction_books_signed_delta():
    start()
    post("SIGNAL", 21, **dict(INVEST, fee=3))
    post("SESSION", 22, **BAR)
    post("SIGNAL", 22, **dict(BUY, side="SELL", horizon="INVEST", limit=105))
    post("SESSION", 23, **BAR)
    terms = dict(ASSET, action="DIVIDEND", action_id="div", ex_date="2026-01-23",
                 payment_date="2026-01-27", record_date="2026-01-26")
    initial = post("ACTION", 23, **terms, cash_paise=12)
    assert not initial["positions"] and initial["cash"][0]["unsettled"] == 468
    assert post("ADVANCE", 27)["cash"][0]["balance"] == 10045
    revised = post("ACTION", 28, **terms, cash_paise=10, replaces=initial["actions"][0]["ref"])
    assert revised["cash"][0]["balance"] == 10037 and not revised["unsettled"]
    assert revised["history"][-1]["amount"] == -8
    with pytest.raises(HTTPException, match="duplicating"):
        post("ACTION", 28, **dict(terms, action_id="duplicate"), cash_paise=10)


def test_no_entitlement_for_purchase_on_ex_day_or_retroactive_split():
    start()
    post("SIGNAL", 21, **INVEST)
    post("SESSION", 22, **BAR)
    early = post("ACTION", 22, **ASSET, action="DIVIDEND", action_id="div",
                 ex_date="2026-01-22", cash_paise=100, payment_date="2026-01-26")
    assert not early["unsettled"] and not early["cash"][0]["dividends"]
    rights = post("ACTION", 27, **ASSET, action="RIGHTS", action_id="rights",
                  ex_date="2026-01-27", new_units=1, old_units=3, price_paise=100)
    row = rights["actions"][-1]
    assert (row["entitled"], row["remainder"], rights["positions"][0]["quantity"]) == (1,1,4)
    frozen = post("ACTION", 27, **ASSET, action="SPLIT", action_id="split",
                  ex_date="2026-01-23", new_units=2, old_units=1)
    assert frozen["positions"][0]["status"] == "RESTATEMENT_REQUIRED"
    assert frozen["positions"][0]["quantity"] == 4


@pytest.mark.parametrize("terms,code", [
    (dict(action="BONUS"),"FRACTIONAL_UNITS"),
    (dict(action="MERGER", target_isin="INE000A01002"),"MERGER_REVIEW")])
def test_unresolved_events_never_invent_a_fill(terms,code):
    start()
    post("SIGNAL", 21, **INVEST)
    held = post("SESSION", 22, **BAR)
    post("SIGNAL", 22, **INVEST)
    frozen = post("ACTION", 23, **ASSET, **terms, action_id="change",
                  ex_date="2026-01-23", new_units=1, old_units=3)
    p, = frozen["positions"]
    assert (p["status"], p["cost"], p["mark"], p["unrealized"]) == (code,420,None,None)
    assert frozen["cash"][0]["balance"] == held["cash"][0]["balance"]
    assert frozen["cash"][0]["reserved"] == 0 and not frozen["orders"]
    with pytest.raises(HTTPException, match="eligible"):
        post("SESSION", 23, **BAR)


def source(monkeypatch, day, *records):
    # Isolate company-import notifications from this ledger's outbox assertions.
    from research_backend.app import event_transitions
    monkeypatch.setattr(event_transitions, "company", lambda *args: None)
    clock = int(datetime(2026, 1, day, tzinfo=UTC).timestamp()*1000)
    monkeypatch.setattr(providers, "now", lambda: clock)
    batch = company_history.Batch(issuer_id="EXAMPLE", permitted=True, records=list(records))
    return company_history.import_records(batch)["ids"]


def test_per_listing_receipts_do_not_duplicate_or_drop_unpaid_claims(monkeypatch):
    listing, _, receipt = source(monkeypatch, 21, LISTING, dict(LISTING, venue="BSE", key="bse"), DIV)
    new_listing, = source(monkeypatch, 22, dict(LISTING, replaces=listing, end="2026-02-01", end_reason="DELISTED"))
    corrected, = source(monkeypatch, 24, dict(DIV, replaces=receipt, cash_paise=20))
    monkeypatch.setattr(providers, "now", lambda: NOW)
    for day in (21,22,23):
        calendar.save(calendar.Override(day=f"2026-01-{day}", venue="BSE", closed=False, reference="local test"))
    start()
    for venue in ("NSE","BSE"):
        post("SIGNAL", 21, **dict(INVEST, venue=venue))
    for venue in ("NSE","BSE"):
        post("SESSION", 22, **dict(BAR, venue=venue))
    pin = dict(ASSET, issuer_id="EXAMPLE", receipt=receipt)
    first = post("COMPANY", 23, **pin)
    assert post("COMPANY", 23, **pin) == first
    claim, = first["actions"]
    assert claim["known_ms"] == claim["listing_ms"] > claim["record_ms"]
    assert claim["listing_receipt"] == new_listing
    both = post("COMPANY", 23, **dict(pin, venue="BSE"))
    assert both["cash"][0]["unsettled"] == 80 and len(both["unsettled"]) == 2
    with pytest.raises(HTTPException, match="cutoff"):
        post("COMPANY", 23, **dict(pin, receipt=corrected))
    result = post("COMPANY", 24, **dict(pin, receipt=corrected))
    assert sorted(x["amount"] for x in result["unsettled"]) == [40,80]
    assert post("ADVANCE", 28)["cash"][0]["balance"] == 9280


def test_filing_uses_current_listing_revision_and_half_open_interval(monkeypatch):
    filing = dict(SOURCE, kind="FILING", key="FY25", published="2025-05-01T12:00:00+05:30",
                  period="2025-03-31", frequency="ANNUAL", scope="CONSOLIDATED", currency="INR",
                  unit="PAISE", values={"revenue":120000})
    listing, receipt = source(monkeypatch, 21, LISTING, filing)
    amended, = source(monkeypatch, 22, dict(LISTING, replaces=listing, end="2026-01-23", end_reason="DELISTED"))
    monkeypatch.setattr(providers, "now", lambda: NOW)
    start()
    post("SIGNAL", 21, **INVEST)
    post("SESSION", 22, **BAR)
    with pytest.raises(HTTPException, match="listing"):
        post("COMPANY", 23, **ASSET, issuer_id="EXAMPLE", receipt=receipt)
    known = post("COMPANY", 22, **ASSET, issuer_id="EXAMPLE", receipt=receipt)
    assert known["filings"][0]["listing_receipt"] == amended
    assert known["filings"][0]["record_ms"] < known["filings"][0]["known_ms"]
    assert not holdings.current("user", through=3)["filings"]
