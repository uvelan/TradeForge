"""Reproducible inputs for the isolated practice book. No account or profile dependencies."""
from datetime import datetime

from .holdings_contracts import EVENT
from .markets.contracts import IST, digest


def scenario():
    cash = dict(venue="NSE", symbol="ACME")
    renamed = dict(venue="NSE",symbol="ACME2")
    fx = dict(venue="FX",symbol="EURUSD")
    isin = "INE000A01001"
    identity = digest(["NSE",isin])
    records = []

    def add(key, day, kind, **terms):
        event = EVENT.validate_python(dict(key=key,day="2026-"+day,kind=kind,**terms))
        records.append((event, None))
        return event

    def filing(key, day, value, replaces=None):
        record = dict(issuer_id="EXAMPLE", key="FY25", period="2025-03-31", replaces=replaces,
                      known_ms=int(datetime.fromisoformat("2026-"+day+"T16:00:00").replace(tzinfo=IST).timestamp()*1000),
                      metrics_digest=digest({"synthetic_revenue":value}))
        ref = digest(["PRACTICE_FILING",record])
        event = add(key,day,"COMPANY",**cash,issuer_id="EXAMPLE",receipt=ref)
        records[-1] = (event, dict(isin=isin,filing=dict(record,receipt=ref)))
        return ref

    add("open","01-21","OPEN",inr=2000000,usd=500000)
    buy = dict(**cash,isin=isin,horizon="INVEST",period="D1",side="BUY",review_date="2026-02-02")
    add("first","01-21","SIGNAL",**buy,quantity=10,limit=10020,fee=3)
    add("first-open","01-22","SESSION",**cash,open=10000,high=10500,low=9900,close=10400,adjusted_close=5000)
    add("second","01-22","SIGNAL",**buy,quantity=5,limit=11100,fee=2)
    add("fx","01-22","SIGNAL",**fx,horizon="SWING",period="D1",side="BUY",quantity=1000,
        limit=120000,fee=5,stop=108000,trail=2000,max_sessions=5,financing_per_day=-3)
    add("second-open","01-23","SESSION",**cash,open=11000,high=11500,low=10900,close=11200)
    add("fx-open","01-23","SESSION",**fx,open=110000,ask=110010,high=113000,low=109500,close=112000)
    add("weekly","01-23","SIGNAL",**cash,isin=isin,horizon="SWING",period="W1",side="BUY",
        quantity=2,limit=12000,stop=10000,trail=500,max_sessions=3,fee=2)
    add("nse-holiday","01-26","ADVANCE")
    add("weekend-gap","01-26","SESSION",**fx,open=107000,ask=107010,high=107500,low=106000,close=107100,exit_fee=4)
    add("convert","01-26","CONVERT",source="USD",amount=10000,rate_num=83,rate_den=1,fee=5)
    add("weekly-open","01-27","SESSION",**cash,open=11400,high=12000,low=10800,close=11900)
    previous = filing("filing","01-27",100000)
    add("split","01-28","ACTION",**cash,action_id="split",action="SPLIT",ex_date="2026-01-28",
        old_units=1,new_units=2)
    add("cash-gap","01-28","SESSION",**cash,open=5400,high=5600,low=5000,close=5500,exit_fee=4)
    add("reduce","01-28","SIGNAL",**cash,isin=isin,horizon="INVEST",period="D1",side="SELL",
        quantity=7,limit=5000,fee=3)
    dividend = dict(**cash,action_id="dividend",action="DIVIDEND",ex_date="2026-01-29",
                    record_date="2026-01-30",payment_date="2026-02-02")
    original = add("dividend","01-29","ACTION",**dividend,cash_paise=10)
    add("partial","01-29","SESSION",**cash,open=6000,high=6100,low=5900,close=6000)
    pin = digest([identity,original.model_dump(exclude={"kind","key","day","venue","symbol"})])
    add("amend","01-30","ACTION",**dividend,cash_paise=12,replaces=pin)
    filing("filing-revision","01-30",97500,previous)
    add("rename","01-30","ACTION",**cash,action_id="name",action="SYMBOL_CHANGE",
        ex_date="2026-01-30",new_symbol="ACME2")
    add("bonus","02-02","ACTION",**renamed,action_id="bonus",action="BONUS",ex_date="2026-02-02",
        old_units=1,new_units=1)
    add("rights","02-03","ACTION",**renamed,action_id="rights",action="RIGHTS",ex_date="2026-02-03",
        old_units=2,new_units=1,price_paise=2500)
    add("review","02-03","SESSION",**renamed,open=3100,high=3250,low=3000,close=3200)
    add("delist","02-04","ACTION",**renamed,action_id="delist",action="DELISTED",ex_date="2026-02-04")
    return records
