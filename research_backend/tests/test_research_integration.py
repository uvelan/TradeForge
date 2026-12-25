from test_research_execution import AT, plan, quote
from test_research_lab import ROOT, api, cash_api  # noqa: F401
from test_research_trials import manifest

from research_backend.app import db
from research_backend.app.markets.contracts import digest
from research_backend.app.markets.research_experiments import RULE

PATH = ROOT + "/experiments"


def quotes():
    return {name: [quote(5, symbol=symbol).model_dump(),
                   quote(81, symbol=symbol, bid_paise=10100, ask_paise=10110).model_dump()]
            for name, symbol in (("long", "TEST"), ("short", "ALT"))}


def design(tapes):
    tape_digest = digest(dict(quotes=tapes))
    plans = [plan(decision_id="long", stop_paise=9800), plan(decision_id="short", symbol="ALT",
             stop_paise=10200, side="SELL", short_status="ELIGIBLE")]
    requests = [dict(plan=p.model_dump(), issuer=p.symbol, sector=p.symbol, cash_paise=60000, risk_paise=2000)
                for p in plans]
    limits = dict(capital_paise=200000, risk_paise=10000, loss_limit_paise=10000, slots=2, sector_slots=1,
                  max_attempts=3, max_age_ms=60000)
    protocol = manifest(opportunities=[dict(symbol=s, cutoff=AT, end=AT+100) for s in ["ALT","TEST"]],
                        feed="SYNTHETIC", start=AT, end=AT+100, horizon_ms=100, variants=["fixed"],
                        strategy=digest([RULE, limits, requests, tape_digest]), costs=digest([]))
    return dict(protocol=protocol.model_dump(), requests=requests, limits=limits, tape_digest=tape_digest)


def test_frozen_long_and_short_book_reconcile_without_paper_writes(api):
    tapes = quotes()
    spec = design(tapes)
    key = api.post(PATH + "/register", json=spec).json()["trial"]
    url = PATH + "/" + key
    assert api.get(url).json()["book"] is None
    payload = dict(spec=spec, tapes=dict(quotes=tapes))
    tapes["long"][1]["bid_paise"] += 1
    assert api.post(url + "/replay", json=payload).status_code == 409
    tapes["long"][1]["bid_paise"] -= 1
    assert not api.get(url).json()["trial"]["seal"]
    spec["limits"]["slots"] = 1
    assert api.post(url + "/replay", json=payload).status_code == 409
    spec["limits"]["slots"] = 2
    response = api.post(url + "/replay", json=payload)
    assert response.status_code == 200, response.text
    assert api.get(url).json() == response.json()
    state = response.json()["book"]
    assert all(o["status"] == "SETTLED" for o in state["orders"].values())
    assert state["orders"]["long"]["net_paise"] > 0 and state["orders"]["short"]["net_paise"] < 0
    # 5*(10100 - 10000) + 5*(9990 - 10110) = -100 paise gross.
    assert state["cash_paise"] == 200000 - 100 - state["fees_paise"]
    assert state["held_paise"] == state["risk_paise"] == 0
    assert api.post(url + "/replay", json=payload).status_code == 409
    for table in ("paper_audit", "market_ticket", "market_capture"):
        assert not db.rows(f"SELECT * FROM {table}")


def test_unfilled_cover_survives_journal_reopen(api):
    tapes = quotes()
    tapes["short"].pop()
    spec = design(tapes)
    key = api.post(PATH + "/register", json=spec).json()["trial"]
    url = PATH + "/" + key
    first = api.post(url + "/replay", json=dict(spec=spec, tapes=dict(quotes=tapes))).json()
    state = api.get(url).json()["book"]
    assert first["book"] == state
    short = state["orders"]["short"]
    assert short["status"] == "UNRESOLVED" and short["open_qty"] == 5
    assert short["net_paise"] is None and state["held_paise"] > 0
    assert "UNRESOLVED_CLOSE" in state["locks"]
