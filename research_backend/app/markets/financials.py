"""Optional annual statement joins. Receipt dates never inherit the fiscal year-end."""
import asyncio
import json
import math
from datetime import UTC, date, datetime
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException

from . import intelligence, providers, tape
from .contracts import Instrument, check

router=APIRouter()
BASE="https://financialmodelingprep.com/stable/"


def number(row,key):
    value=row.get(key)
    if type(value) not in (float,int) or not math.isfinite(value) or abs(value)>10**18:
        return None
    return value


def statement_rows(rows,symbol):
    result={}
    for row in rows:
        check(row["symbol"]==symbol,"Mismatched issuer",409)
        if row.get("period")!="FY" or row.get("reportedCurrency")!="INR":
            continue
        day=date.fromisoformat(row["date"])
        check(day not in result and day<=datetime.now(UTC).date(),"Conflicting statement dates",409)
        result[day]=row
    return result


def annual(records,symbol):
    reports=[statement_rows(records[k],symbol) for k in
             ("key-metrics","income-statement","balance-sheet-statement","cash-flow-statement")]
    dates=sorted(set.intersection(*(set(r) for r in reports)))
    output=[]
    for d in dates:
        metrics,income,balance,cash=(r[d] for r in reports)
        scopes=[str(row.get("scope") or "").strip().upper() for row in (metrics,income,balance,cash)]
        check(len(set(scopes)-{""})<=1,"Statement scopes disagree for "+d.isoformat(),409)
        scope=scopes[0] if len(set(scopes))==1 and scopes[0] in ("CONSOLIDATED","STANDALONE") else None
        raw=dict(market_cap=number(metrics,"marketCap"),ev=number(metrics,"enterpriseValue"),
                 debt=number(balance,"totalDebt"),cash=number(balance,"cashAndCashEquivalents"),
                 ebitda=number(income,"ebitda"),fcf=number(cash,"freeCashFlow"),
                 roic=number(metrics,"returnOnInvestedCapital"),ebit=number(income,"operatingIncome"),
                 interest=number(income,"interestExpense"),short_debt=number(balance,"shortTermDebt"),
                 revenue=number(income,"revenue"))
        if raw["roic"] is not None:
            raw["roic"]=round(100*raw["roic"],6)
        def quotient(a,b,scale=1):
            x,y=raw[a],raw[b]
            return intelligence.ratio(x,y,scale) if x is not None and y is not None else None
        output.append(dict(period=d.isoformat(),currency="INR",frequency="FY",
                           filing_date=income.get("filingDate"),accepted=income.get("acceptedDate"),
                           scope=scope,reported_scopes=scopes,values=raw,fcf_yield=quotient("fcf","market_cap",100),
                           ev_ebitda=quotient("ev","ebitda"),margin=quotient("ebit","revenue",100),
                           interest_cover=quotient("ebit","interest"),
                           near_term_debt_over_cash=quotient("short_debt","cash")))
    check(output and all(max(r,default=None)==dates[-1] for r in reports),
          "No matching latest annual statements in INR",409)
    return output


def fact(req,annuals,sector,recorded):
    last=annuals[-3:]
    check(len(last)==3 and all(330 <= (date.fromisoformat(b["period"])-date.fromisoformat(a["period"])).days <= 400
                              for a,b in zip(last,last[1:])),"Three consecutive full fiscal years required",409)
    check(len({year.get("scope") for year in last})==1,"Three comparable statement scopes required",409)
    v=last[-1]["values"]
    fields={k:v[k] for k in ("market_cap","ev","fcf","ebitda","debt","cash")}
    fields.update({"roic"+str(i):year["values"]["roic"] for i,year in enumerate(last,1)})
    check(all(x is not None for x in fields.values()) and fields["market_cap"]>0,
          "Incomplete financial evidence",409)
    for name in ("interest_cover","near_term_debt_over_cash","margin"):
        if last[-1][name] is not None:
            fields[name]=last[-1][name]
    if last[-2]["margin"] is not None and "margin" in fields:
        fields["margin_change_pp"]=fields["margin"]-last[-2]["margin"]
    return intelligence.Fact(venue=req.venue,symbol=req.symbol,kind="FINANCIAL",sector=sector,
        title="Annual INR statements through "+last[-1]["period"]+" · observation date",
        source=BASE+"key-metrics?symbol="+quote(req.symbol+".NS",safe=""),
        published=recorded,frequency="ANNUAL",scope=last[-1].get("scope"),period=last[-1]["period"],currency="INR",reliability="AGGREGATOR",values=fields)


async def request(client,endpoint,symbol,key):
    try:
        params=dict(symbol=symbol,apikey=key)
        if endpoint!="profile":
            params["limit"]=10
        if endpoint not in ("earnings","profile"):
            params["period"]="annual"
        body=json.loads(await providers.read(client,endpoint,params=params,limit=2_000_000))
        check(isinstance(body,list) and body,"No data for "+endpoint,502)
        return body
    except (ValueError,TimeoutError,httpx.HTTPError):
        raise HTTPException(502,"Statement provider unavailable for "+endpoint) from None


@router.post("/annual")
async def update(req:Instrument):
    check(req.venue=="NSE","Annual feed requires an NSE symbol")
    key=providers.env("FMP_KEY")
    check(key,"Set the server-side financial data key",503)
    symbol=req.symbol+".NS"
    data={}
    async with httpx.AsyncClient(base_url=BASE,trust_env=False,follow_redirects=False,timeout=12) as client:
        for name in ("profile","key-metrics","income-statement","balance-sheet-statement","cash-flow-statement"):
            data[name]=await request(client,name,symbol,key)
            await asyncio.sleep(.3)
        try:
            estimates=await request(client,"earnings",symbol,key)
        except HTTPException:
            estimates=[]
    try:
        profile=data["profile"][0]
        check(profile["symbol"]==symbol and profile["currency"]=="INR","Issuer mismatch",409)
        rows=annual(data,symbol)
        recorded=datetime.now(UTC).isoformat(timespec="milliseconds")
        filing=fact(req,rows,(profile.get("sector") or "")[:60],recorded)
        earnings=[]
        for item in estimates:
            if item.get("symbol")!=symbol or item.get("date","")>recorded[:10]:
                continue
            actual,expected=number(item,"epsActual"),number(item,"epsEstimated")
            if actual is not None and expected is not None:
                earnings.append(dict(day=item["date"],actual=actual,estimate=expected,delta=round(actual-expected,6)))
    except (KeyError,ValueError,TypeError,IndexError,AttributeError,OverflowError):
        raise HTTPException(502,"Provider returned an invalid statement") from None
    await asyncio.to_thread(intelligence.ingest,intelligence.Batch(items=[filing]))
    return await asyncio.to_thread(tape.report,"ANNUAL",dict(request=req.model_dump(),recorded=recorded,
        facts=filing.model_dump(),annual=rows,earnings=earnings,
        note="Fiscal year-end valuation. EPS comparisons are retrospective. Estimate vintage is unverified."))
