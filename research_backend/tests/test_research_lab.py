"""Small deterministic boundary tests. Actual market replay lives in the public CI job."""
import pytest
from fastapi import HTTPException

from research_backend.app import db, agent_charges, agent_participation, agent_pairs
from research_backend.app.markets import history, research_inputs, research_lab as lab, research_routes
from research_backend.app.markets.contracts import Session
from test_company_history import api, submit, SOURCE, LISTING, MEMBER, ISIN

ROOT = "/api/markets/research-lab"
DAYS = ["2025-01-06","2025-01-07","2025-01-08","2025-01-09","2025-01-10","2025-01-13"]


def session(day, provider="UPSTOX", index=False):
    spec = Session(venue="NSE",symbol="TEST" if not index else "SECTOR",day=day)
    start,end = [int(t.timestamp()*1000) for t in spec.bounds]
    bars = [[t,10000,10010,9990,10000,10000] for t in range(start,end,60000)]
    if not index:
        bars[29][2:5] = [10200,9990,10150]
        bars[59][2:5] = [10010,9700,9800]
        for i in (29,59):
            bars[i][5] *= 5
    src = ("NSE_EQ|"+ISIN if provider=="UPSTOX" else "M1") if not index else dict(
        sector="Technology",index=MEMBER["index"],reference=SOURCE["source"])
    return history.publish(spec,provider,"INDEX" if index else "TRADE",src,bars,end)


def identity(api):
    submit(api,LISTING,MEMBER,dict(SOURCE,key="sector",kind="SECTOR",sector="Technology",start="2025-01-01"))


@pytest.mark.parametrize("provider",["UPSTOX","KITE_NSE"])
def test_broker_evidence_requires_dated_matching_sector_and_five_days(api,provider):
    identity(api)
    current = session(DAYS[-1],provider)
    assert agent_participation.context(current) is None
    for day in DAYS[:-1]:
        session(day,provider)
    assert agent_participation.context(current) is None
    session(DAYS[-1],provider,True)
    name,prices,volumes = agent_participation.context(current)
    assert name==MEMBER["index"] and len(prices)==375 and len(volumes)==5
    prior,daily = agent_pairs._context(current)
    assert prior["day"]==DAYS[-2] and daily["week"]==(10000,10200,9700,10000)
    assert research_inputs.issuer_at("NSE","TEST",current["day"],current["start"]) is None
    assert agent_participation.context(dict(current,source="wrong")) is None


def test_gap_and_lookahead(api):
    bars=session(DAYS[0])["bars"]
    before=lab.features(bars,30)
    bars[30][4]=1
    assert before==lab.features(bars,30) and before["side"]=="BUY"
    bars[12][0]+=60000
    with pytest.raises(HTTPException):
        lab.features(bars,30)


def test_sides_rejections_and_integrity(api):
    identity(api)
    session(DAYS[0])
    query=dict(venue="NSE",symbols=["TEST"],provider="UPSTOX",start=DAYS[0],end=DAYS[0])
    assert api.post(ROOT,json={**query,"order_authority":True}).status_code==422
    assert api.post(ROOT,json={**query,"short_eligible":["OTHER"]}).status_code==422
    long=api.post(ROOT,json=query).json()
    assert long["summary"]["sides"]["SELL"]["count"]==0
    assert long["summary"]["missed"]["Short simulation disabled"]["count"]==1
    query.update(short_eligible=["TEST"])
    first=api.post(ROOT,json=query).json()
    assert api.post(ROOT,json=query).json()==first
    assert first["order_authority"] is False and first["promotion"]=="BLOCKED"
    assert api.get(ROOT+"?venue=NSE").json()["inventory"][0]["sessions"]==1
    url=ROOT+"/NSE/"+first["id"]
    details=api.get(url).json()
    assert details["verification"] is None
    buy,sell=[r for r in details["rows"] if r.get("trade")]
    assert buy["trade"]["entry_ms"]==buy["signal"]["at"]+60000
    assert sell["trade"]["side"]=="SELL" and sell["trade"]["net"]<0
    assert api.get(url+"?offset=-1").status_code==422
    assert api.get(url.replace("NSE","BSE")).status_code==404
    with db.transaction() as conn:
        conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)",("0"*64,research_routes.RUN+"NSE",1,"{}"))
    assert api.get(ROOT+"/NSE/"+"0"*64).status_code==409


def test_sell_costs_and_concentration():
    assert lab.price_trade("NSE","SELL",10,10200,10000,3)["fees"]==agent_charges.india("NSE",100030,101960)
    spec=lab.Study(venue="NSE",symbols=["TEST"],provider="UPSTOX",start=DAYS[0],end=DAYS[0])
    rows=[dict(reason=None,sector="IT",symbol=x,signal=dict(close=10000,break_bp=1)) for x in ("B","A")]
    lab.allocate(rows,spec,0)
    assert rows[0]["reason"]=="Portfolio concentration" and rows[1]["reason"] is None
    lab.allocate(rows,spec,-spec.capital_paise//100)
    assert rows[1]["reason"]=="Daily loss limit"
