"""No preview path may mutate a ledger, report, or schedule."""
from test_research_lab import DAYS, ROOT, api, cash_api, session  # noqa: F401
from research_backend.app import db
from research_backend.app.markets import history
from research_backend.app.markets.contracts import Session


def test_side_filter_is_applied_before_one_slot_and_preview_is_pure(api):
    raw = session(DAYS[0], "YAHOO")
    bars = raw["bars"]
    bars[29][2:5] = [10010, 9850, 9860]
    history.publish(Session(venue="NSE", symbol="ALT", day=DAYS[0]), "YAHOO",
                    "TRADE", "M1", bars, raw["end"])
    spec = dict(venue="NSE", provider="YAHOO", start=DAYS[0], end=DAYS[0],
                symbols=["TEST","ALT"], short_eligible=["TEST","ALT"], max_positions=1)
    def counts():
        return [db.one(f"SELECT count(*) AS n FROM {t}")["n"] for t in
                ("desk_report", "market_ticket", "paper_audit", "desk_policy")]
    before = counts()
    def preview(direction):
        response = api.post(ROOT + "/preview?direction=" + direction, json=spec)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["count"] == len(data["fills"]) and not data["saved"] and not data["truncated"]
        return data["fills"]
    mixed = preview("MIXED")
    assert mixed[0]["side"] == "BUY" and mixed[0]["symbol"] == "TEST"
    shorts = preview("SELL")
    assert shorts[0]["symbol"] == "ALT" and shorts[0]["entry_ms"] == mixed[0]["entry_ms"]
    assert all(t["side"] == "SELL" for t in shorts)
    assert api.post(ROOT + "/preview?direction=invalid", json=spec).status_code == 422
    assert api.post(ROOT + "/preview?offset=999", json=spec).status_code == 422
    assert counts() == before


def test_opposite_side_only_has_no_preview_fills(api):
    raw = session(DAYS[0], "YAHOO")
    bars = raw["bars"]
    bars[59][2:5] = [10010, 9990, 10000]
    history.publish(Session(venue="NSE", symbol="ALT", day=DAYS[0]), "YAHOO",
                    "TRADE", "M1", bars, raw["end"])
    spec = dict(venue="NSE", provider="YAHOO", start=DAYS[0], end=DAYS[0],
                symbols=["ALT"], short_eligible=["ALT"])
    result = api.post(ROOT + "/preview?direction=SELL", json=spec)
    assert result.status_code == 200, result.text
    assert result.json()["count"] == 0
    assert result.json()["saved"] is False


def test_saved_report_pages_share_complete_diagnostics(api):
    for day in DAYS:
        session(day, "YAHOO")
    spec = dict(venue="NSE", provider="YAHOO", start=DAYS[0], end=DAYS[-1], symbols=["TEST"])
    run = api.post(ROOT, json=spec).json()
    path = ROOT + "/NSE/" + run["id"]
    initial = api.get(path).json()
    second = api.get(path + "?offset=50").json()
    assert len(initial["rows"]) == 50 and len(second["rows"]) == 16
    assert initial["cohort"] == second["cohort"]
    assert initial["cohort"]["n"] == 66
    assert initial["cohort"]["priced"] == run["summary"]["total"]["count"]
    assert initial["monitor"] == second["monitor"]
    assert not initial["monitor"]["order_authority"]
    assert initial["cohort"]["tariff"] is None
