import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from research_backend.app import db
from research_backend.app.markets import routes, store, providers, fundamentals, daily_store, tape
from research_backend.app.markets.contracts import Instrument
from research_backend.app.markets.chart_research import Request, evaluate

BASE="/api/markets"
SCOPE={"venue":"NSE","symbol":"TEST"}
ITEM=dict(**SCOPE,isin="INE000A01001",sector="Technology",source="https://example.org/filing",
          frequency="ANNUAL",scope="CONSOLIDATED",published="2025-05-01T10:00:00+05:30",period="2025-03-31",
          unit="crore",format="csv",content="metric,value\nrevenue,400\nnet_income,20\nequity,100\ndebt,100\nshares,500000\neps,5")


@pytest.fixture
def api(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DATABASE",tmp_path/"test.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
    monkeypatch.setattr(providers,"now",lambda:1780000000000)
    app=FastAPI()
    app.include_router(routes.router)
    with TestClient(app,base_url="http://127.0.0.1:4180",client=("127.0.0.1",1000),
                    headers={"Origin":"http://127.0.0.1:4180"}) as c:
        yield c


def submit(api,item):
    path=BASE+"/fundamentals/import"
    p=api.post(path,json=item)
    assert p.status_code==200,p.text
    r=api.post(path,json=dict(item,confirm=p.json()["confirm"]))
    assert r.status_code==200,r.text
    return r.json()


def test_import_preview_and_cutoff(api):
    path=BASE+"/fundamentals/company"
    p=api.post(BASE+"/fundamentals/import",json=ITEM)
    assert p.json()["values"]["revenue"]==4_000_000_000
    assert api.get(path,params=SCOPE).json()["history"]==[]
    submit(api,dict(ITEM,period="2024-03-31",content="metric,value\nrevenue,200\nequity,100"))
    first=submit(api,ITEM)
    assert submit(api,ITEM)["added"]==0
    assert api.get(path,params=dict(SCOPE,at=1779999999999)).json()["history"]==[]
    assert api.get(path,params=dict(SCOPE,venue="BSE")).json()["history"]==[]
    data=api.get(path,params=SCOPE).json()
    assert data["metrics"]["roe"]==20
    assert data["metrics"]["revenue_yoy"]==100
    assert data["metrics"]["eps"]==5
    assert data["metrics"]["net_margin"]==5
    assert data["order_authority"] is False
    amendment=dict(ITEM,format="json",content='{"revenue":300}')
    preview=api.post(BASE+"/fundamentals/import",json=amendment).json()
    assert preview["previous"]==first["id"]
    assert api.post(BASE+"/fundamentals/import",json=dict(amendment,confirm=preview["confirm"])).status_code==409
    assert api.post(BASE+"/fundamentals/import",json=dict(amendment,replaces=preview["previous"],
                    confirm=preview["confirm"])).json()["added"]==1
    assert submit(api,amendment)["added"]==0
    new=api.get(path,params=SCOPE).json()
    assert new["metrics"]["revenue"]==3e9
    assert len(new["filings"])==3


def test_screen_gate_uses_data_at_open_and_frozen_rules(api):
    spec=dict(venue="NSE",symbols=["TEST"],name="Debt",kind="screen",revision=0,
              groups=[[dict(metric="debt_equity",op="<",value=1)]])
    first=api.post(BASE+"/watchlists",json=spec).json()["id"]
    submit(api,ITEM)
    assert fundamentals.eligible_at(first,"NSE","TEST",providers.now()-1) is None
    assert fundamentals.eligible_at(first,"NSE","TEST",providers.now()) is False
    spec["groups"][0][0]["value"]=2
    second=api.post(BASE+"/watchlists",json=dict(spec,revision=1)).json()["id"]
    assert fundamentals.eligible_at(second,"NSE","TEST",providers.now()) is True
    assert fundamentals.eligible_at(first,"NSE","TEST",providers.now()) is False


def test_xbrl_restrict_context_and_units(api):
    raw="""<xbrl><context id="last"><period><instant>2025-03-31</instant></period></context>
      <unit id="cash"><measure>iso4217:INR</measure></unit>
      <Assets contextRef="last" unitRef="cash">35200</Assets>
      <Equity contextRef="other" unitRef="cash">1100</Equity></xbrl>"""
    submit(api,dict(ITEM,format="xbrl",content=raw))
    metrics=api.get(BASE+"/fundamentals/company",params=SCOPE).json()["metrics"]
    assert metrics=={"assets":35200}
    for invalid in ["<!DOCTYPE foo>"+raw,raw.replace(":INR",":USD"),raw.replace("2025-","2024-")]:
        assert api.post(BASE+"/fundamentals/import",json=dict(ITEM,format="xbrl",content=invalid)).status_code==422


def test_saved_company_and_daily_prices(api,monkeypatch):
    monkeypatch.setattr(db,"utc_now",lambda:"2025-07-10T12:00:00.000Z")
    bars=[dict(date="2025-07-09",open=96,low=94,high=103,close=100,volume=900)]
    daily_store.save(Instrument(**SCOPE),"HISTORY","prices",dict(bars=bars,basis="CLOSE"))
    assert api.get(BASE+"/charts/series",params=SCOPE).json()["bars"][0]["volume"]==900
    evidence=dict(profile=dict(data={"sector":"Refineries"}),
                  peers=dict(data=[{"instrument_key":"NSE_EQ|INE000B01001"}]),
                  annual=dict(params=dict(type="consolidated"),units_in="crore",
                              data={"2025-03":{"Profit After Tax":40,"Revenue":200,"EPS - Basic":5}}))
    tape.report("COMPANY",dict(request=dict(**SCOPE,isin=ITEM["isin"]),evidence=evidence))
    data=api.get(BASE+"/fundamentals/company",params=SCOPE).json()
    assert data["metrics"]["pe"]==20
    assert data["metrics"]["net_margin"]==20
    assert data["metrics"]["revenue"]==2_000_000_000
    assert data["competitors"]==evidence["peers"]["data"]
    assert data["sector"]=="Refineries"


def test_screen_and_alerts(api):
    submit(api,ITEM)
    spec=dict(venue="NSE",symbols=["TEST","EMPTY"],rules=[dict(metric="debt_equity",weight=100,low=2,high=0)],
              groups=[[dict(metric="score",op=">",value=65)]])
    data=api.post(BASE+"/fundamentals/screen",json=spec).json()["rows"]
    assert data[0]["score"]==50 and data[0]["matches"] is False
    assert data[1]["score"] is None and data[1]["matches"] is None
    saved=dict(spec,name="Solvency",kind="alert",revision=0)
    assert api.post(BASE+"/watchlists/alerts",json=saved).status_code==200
    assert api.post(BASE+"/watchlists/alerts",json=saved).status_code==409
    fundamentals.evaluate_alerts()
    prev=api.get(BASE+"/fundamentals/company",params=SCOPE).json()["history"][0]["id"]
    submit(api,dict(ITEM,replaces=prev,content=ITEM["content"].replace("debt,100","debt,10")))
    fundamentals.evaluate_alerts()
    fundamentals.evaluate_alerts()
    events=api.get(BASE+"/events").json()["items"]
    assert [e["stage"] for e in events].count("SCREEN_ENTERED")==1
    assert not db.rows("SELECT * FROM market_ticket")


def test_studies_are_identical_on_both_venues():
    bars=[dict(time=i*60000,open=100+i,high=102+i,low=99+i,close=101+i,volume=10) for i in range(30)]
    studies=[dict(id=k,period=14) for k in ["sma","rsi","atr","macd","cmf","obv","mfi","profile"]]
    def run(venue):
        return evaluate(Request(venue=venue,bars=bars,volume="trade",studies=studies))["results"]
    assert run("NSE")==run("FX")==run("BSE")
    results=run("NSE")
    assert sum(p["volume"] for p in results[-1]["profile"])==300
    assert results[5]["series"]["On-balance volume"][-1]["value"]==290
    assert results[6]["series"]["Money flow index"][-1]["value"]==100
