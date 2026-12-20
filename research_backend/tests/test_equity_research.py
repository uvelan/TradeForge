import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from research_backend.app import db
from research_backend.app.markets import routes, store, providers, fundamentals, daily_store, tape
from research_backend.app.markets.contracts import Instrument
from research_backend.app.markets.chart_research import Request, evaluate

BASE="/api/markets"
SCOPE={"venue":"NSE","symbol":"TEST"}


def test_chart_volume_studies_use_exact_anchor_and_closed_bars(api):
    bars = [dict(time=i * 60000, open=p, high=p+1, low=p-1, close=p, volume=v)
            for i,(p,v) in enumerate([(10,2),(12,3),(11,4)])]
    body = dict(venue="NSE", bars=bars, volume="trade",
                studies=[dict(id=k, period=2, **({"anchor":60000} if k=="anchored" else {}))
                         for k in ["vwap","anchored","obv","mfi","cmf","profile"]])
    url = BASE + "/indicators/evaluate"
    result = api.post(url, json=body).json()["results"]
    last = [next(iter(r["series"].values()))[-1]["value"] for r in result[:-1]]
    assert last == pytest.approx([100/9,80/7,-1,45,0])
    assert sum(b["volume"] for b in result[-1]["profile"]) == 9
    for anchor in [None, 1, 180000]:
        body["studies"][1]["anchor"] = anchor
        assert api.post(url, json=body).status_code == 422
    body["studies"][1]["anchor"] = 60000
    bars[1]["partial"] = True
    assert api.post(url, json=body).status_code == 422
    bars[1]["partial"] = False
    bars[1]["volume"] = None
    assert api.post(url, json=body).status_code == 422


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
    # The filing arrives before the first scheduled evaluation.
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


def test_future_provider_period_cannot_qualify_a_stock(api):
    evidence=dict(annual=dict(params=dict(type="consolidated"),units_in="crore",
                               data={"2025-03":{"Revenue":10},"2028-03":{"Revenue":500}}))
    tape.report("COMPANY",dict(request=dict(**SCOPE,isin=ITEM["isin"]),evidence=evidence))
    spec=dict(venue="NSE",symbols=["TEST"],groups=[[dict(metric="revenue",op=">",value=1e9)]])
    row=api.post(BASE+"/fundamentals/screen",json=spec).json()["rows"][0]
    assert row["matches"] is False and row["period"]=="2025-03"


def test_working_capital_days_need_both_balances_and_current_flow():
    now=dict(revenue=365,receivables=40,payables=20,cost_of_goods=365)
    previous=dict(revenue=730,cost_of_goods=500)
    metrics=fundamentals.derived(now,previous)
    assert "receivable_days" not in metrics and "payable_days" not in metrics
    assert fundamentals.derived(now,dict(previous,receivables=20))["receivable_days"]==30


def test_cash_flow_growth_can_use_derived_prior_cash_flow(api):
    for year,flow in [(2024,30),(2025,40)]:
        submit(api,dict(ITEM,period=f"{year}-03-31",content=f"metric,value\noperating_cash_flow,{flow}\ncapex,10"))
    data=api.get(BASE+"/fundamentals/company",params=SCOPE).json()
    assert data["metrics"]["fcf_yoy"]==50


def test_xbrl_rejects_mixed_entities(api):
    xml="""<xbrl><unit id="rs"><measure>INR</measure></unit>
    <context id="one"><entity><identifier>A</identifier></entity><period><instant>2025-03-31</instant></period></context>
    <context id="two"><entity><identifier>B</identifier></entity><period><instant>2025-03-31</instant></period></context>
    <Assets contextRef="one" unitRef="rs">500</Assets>
    <TotalDebt contextRef="two" unitRef="rs">300</TotalDebt></xbrl>"""
    assert api.post(BASE+"/fundamentals/import",json=dict(ITEM,format="xbrl",content=xml)).status_code==422


@pytest.mark.parametrize("content",[
    "metric,value,unit\nrevenue,12,34,crore",
    "metric,value,value\nrevenue,1,2",
    "metric,value,unit\nrevenue,20,USD\neps,9,inr",
])
def test_csv_rejects_ambiguous_columns_and_unsupported_amount_units(api,content):
    assert api.post(BASE+"/fundamentals/import",json=dict(ITEM,content=content)).status_code==422


def test_provider_refresh_does_not_report_an_unchanged_filing_as_revised(api):
    def refresh(value,news):
        annual=dict(params=dict(type="consolidated"),units_in="crore",data={"2025-03":{"Revenue":value}})
        tape.report("COMPANY",dict(request=dict(**SCOPE,isin=ITEM["isin"]),
                                   evidence=dict(annual=annual,news=dict(data=news))))
        fundamentals.evaluate_alerts()
    alert=dict(venue="NSE",symbols=["TEST"],kind="alert",name="Accounts",revision=0,trigger="filing")
    assert api.post(BASE+"/watchlists",json=alert).status_code==200
    refresh(100,"First")
    refresh(100,"Second")
    assert [r["stage"] for r in api.get(BASE+"/events").json()["items"]]==["FILING_AVAILABLE"]
    refresh(101,"Third")
    assert [r["stage"] for r in api.get(BASE+"/events").json()["items"]]==["FILING_AVAILABLE","FILING_REVISED"]


def test_alert_distinguishes_new_period_and_restatement(api):
    submit(api,dict(ITEM,period="2024-03-31"))
    alert=dict(venue="NSE",symbols=["TEST"],kind="alert",name="Filings",revision=0,trigger="filing")
    assert api.post(BASE+"/watchlists",json=alert).status_code==200
    first=submit(api,ITEM)
    fundamentals.evaluate_alerts()
    submit(api,dict(ITEM,replaces=first["id"],content=ITEM["content"].replace("400","401")))
    fundamentals.evaluate_alerts()
    fundamentals.evaluate_alerts()
    events=api.get(BASE+"/events").json()["items"]
    assert [r["stage"] for r in events if r["reason"]=="WATCHLIST_ALERT"]==["FILING_AVAILABLE","FILING_REVISED"]


def test_corporate_alert_only_fires_for_issuer_evidence(api):
    alert=dict(venue="NSE",symbols=["TEST","OTHER"],kind="alert",name="Results",revision=0,trigger="action")
    assert api.post(BASE+"/watchlists",json=alert).status_code==200
    event=dict(venue="NSE",symbol="*",kind="EVENT",title="Market event",published=ITEM["published"],
               occurs=ITEM["published"],source=ITEM["source"])
    assert api.post(BASE+"/facts",json={"items":[event]}).status_code==200
    fundamentals.evaluate_alerts()
    assert not api.get(BASE+"/events").json()["items"]
    earnings=dict(event,symbol="TEST",kind="EARNINGS",title="Annual results",scope=ITEM["scope"],
                  currency="INR",period=ITEM["period"],values={"eps":5})
    assert api.post(BASE+"/facts",json={"items":[earnings]}).status_code==200
    fundamentals.evaluate_alerts()
    fundamentals.evaluate_alerts()
    events=api.get(BASE+"/events").json()["items"]
    assert [(e["stage"],e["symbol"]) for e in events]==[("CORPORATE_ACTION","TEST")]


def test_existing_alerts_upgrade_without_replaying_earnings_or_mislabeling_new_period(api,monkeypatch):
    first=submit(api,dict(ITEM,period="2024-03-31"))
    event=dict(**SCOPE,kind="EARNINGS",title="Annual results",published=ITEM["published"],
               occurs=ITEM["published"],source=ITEM["source"],scope=ITEM["scope"],
               currency="INR",period="2024-03-31",values={"eps":5})
    assert api.post(BASE+"/facts",json={"items":[event]}).status_code==200
    now=providers.now()
    for trigger,value in [("action",None),("filing",first["id"])]:
        alert=dict(venue="NSE",symbols=["TEST"],kind="alert",name=trigger,revision=0,trigger=trigger)
        item=api.post(BASE+"/watchlists",json=alert).json()
        with db.transaction() as conn:
            # Pre-upgrade state tracked no period and did not include earnings.
            fundamentals.put(conn,"state/"+item["id"]+"/TEST",dict(value=value,at=now))
    monkeypatch.setattr(providers,"now",lambda:now+1000)
    submit(api,ITEM)
    fundamentals.evaluate_alerts()
    fundamentals.evaluate_alerts()
    events=api.get(BASE+"/events").json()["items"]
    assert [r["stage"] for r in events if r["reason"]=="WATCHLIST_ALERT"]==["FILING_AVAILABLE"]


def test_watchlist_rejects_non_metric_export_columns(api):
    item=dict(venue="NSE",symbols=["TEST"],kind="watchlist",name="Export",revision=0)
    assert api.post(BASE+"/watchlists",json=dict(item,columns=["=1+2"])).status_code==422
    assert api.post(BASE+"/watchlists",json=dict(item,columns=["price","pe_ttm"])).status_code==200
