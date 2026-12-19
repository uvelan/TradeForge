"""Resumable archive windows and time-stamped corporate evidence."""
import asyncio
import csv
import io
import json
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import Field

from .. import db
from . import intelligence as intel, providers as p, sources, tape
from .contracts import IST, Input, check, valid_symbol

router=APIRouter()


class FXRange(Input):
    symbol: Literal["EURUSD","GBPUSD","USDJPY","XAUUSD"]
    start: str
    end: str
    first_hour: int = Field(default=0,ge=0,le=23)
    last_hour: int = Field(default=23,ge=0,le=23)


@router.post("/archive/fx")
async def download_hours(req:FXRange):
    from .. import dukascopy_source as source
    from ..historical_import import FEED
    start,end=sources.span(req.start,req.end,366)
    check(req.first_hour<=req.last_hour,"Invalid hour range")
    last=datetime(end.year,end.month,end.day,req.last_hour,tzinfo=UTC)
    check(last+timedelta(hours=1)<=datetime.now(UTC),"Choose completed UTC hours")
    rows=[]
    for day in (start+timedelta(days=i) for i in range((end-start).days+1)):
        for hour in range(req.first_hour,req.last_hour+1):
            info=dict(day=day.isoformat(),symbol=req.symbol,hour=hour)
            ms=int(datetime(day.year,day.month,day.day,hour,tzinfo=UTC).timestamp())
            check(ms+3600<=p.now()//1000,"Choose completed UTC hours")
            old=await asyncio.to_thread(db.one,"""SELECT source_sha256 FROM historical_imports
                WHERE feed_id=? AND symbol=? AND source_start=? AND source_end=?""",
                (FEED,req.symbol,ms,ms+3600))
            if old:
                rows.append(dict(info,status="CACHED",sha256=old["source_sha256"]))
                continue
            for attempt in range(3):
                try:
                    item=await asyncio.to_thread(source.fetch_hour,source.Hour(**info))
                    rows.append(dict(info,status="IMPORTED",sha256=item["source"]["sha256"]))
                    break
                except HTTPException as exc:
                    if exc.status_code not in (502,504,409) or attempt==2:
                        rows.append(dict(info,status="MISSING",reason=exc.detail))
                        break
                    await asyncio.sleep(2**attempt)
            await asyncio.sleep(.25)
    return await asyncio.to_thread(tape.report,"DATA_IMPORT",dict(request=req.model_dump(),rows=rows,
        complete=all(r["status"]!="MISSING" for r in rows)))


def statements(data):
    periods=defaultdict(dict)
    for item in data["full_statement"]:
        label=item["particular"].strip()
        for point in item["history"]:
            value=point.get("value")
            if value is None:
                continue
            check(isinstance(value,(int,float)) and abs(value)<1e18,"Invalid statement amount",502)
            period=datetime.strptime(point["period"],"%b %Y").strftime("%Y-%m")
            check(label not in periods[period],"Ambiguous line item",409)
            periods[period][label]=value
    check(periods,"Statement unavailable",502)
    return dict(sorted(periods.items()))


def trends(data):
    result=[]
    previous=None
    for period,row in data.items():
        eps=row.get("EPS - Basic")
        result.append(dict(period=period,eps=eps,
            eps_change=round(eps-previous,4) if eps is not None and previous is not None else None,
            net_margin=intel.ratio(row["Profit After Tax"],row["Revenue"],100)
                       if "Profit After Tax" in row and "Revenue" in row else None))
        previous=eps
    return result


def actions(req,rows,source):
    facts=[]
    for row in rows:
        details={x["name"]:x["value"] for x in row["event_details"]}
        announced=details.get("Announcement date")
        if not announced or not row["expiry_date"]:
            continue
        def parsed(day):
            return datetime.strptime(day,"%d %b %Y").replace(tzinfo=IST)
        # A date alone is not evidence that a release was available at market open.
        release=parsed(announced)+timedelta(days=1)
        if release>datetime.now(IST):
            continue
        effective=parsed(row["expiry_date"])
        name=row["name"]
        values={}
        kind="EVENT"
        if name=="Bonus" and row.get("ratio"):
            extra,old=map(int,row["ratio"].split(":"))
            check(extra>0 and old>0,"Invalid bonus ratio")
            values=dict(old=old,new=old+extra)
            kind="SPLIT"
        elif name=="Split" and "Old face value" in details and "New face value" in details:
            old,new=(Decimal(details[k]) for k in ("Old face value","New face value"))
            check(old>new>0,"Review split face values",409)
            values=dict(old=float(new*100),new=float(old*100))
            kind="SPLIT"
        facts.append(intel.Fact(venue=req.venue,symbol=req.symbol,kind=kind,
            published=release.isoformat(),occurs=effective.isoformat(),source=source,
            title=f"{name} · {req.symbol} · {row.get('ratio') or row.get('amount') or 'see filing'}",values=values))
    return facts


@router.post("/company")
async def company(req:sources.Stock):
    await sources.market_quotes([req])
    root=f"/v2/fundamentals/{req.isin}/"
    resources=[("annual","income-statement",{"time_period":"yearly"}),
               ("quarterly","income-statement",{"time_period":"quarterly"}),
               ("cash","cash-flow",{}),("balance","balance-sheet",{}),
               ("owners","share-holdings",{}),("profile","profile",{}),("peers","competitors",{}),
               ("ratios","key-ratios",{}),("actions","corporate-actions",{}),
               ("news","/v2/news",{"category":"instrument_keys","instrument_keys":req.key})]
    evidence,missing,facts={},{},[]
    for key,name,params in resources:
        path=name if name.startswith("/") else root+name
        if key in ("annual","quarterly","cash","balance"):
            params.update(type="consolidated",fs="true")
        try:
            data=await sources.fetch(path,params)
            units=data.get("units_in","") if isinstance(data,dict) else ""
            if key=="news":
                items=[intel.Fact(venue=req.venue,symbol=req.symbol,kind="NEWS",source=r["article_link"],
                    title=r["heading"][:300],published=datetime.fromtimestamp(r["published_time"]/1000,UTC).isoformat())
                    for r in data.get(req.key,[]) if r["published_time"]<=p.now()]
                facts.extend(items)
                data=len(items)
            elif key=="actions":
                facts.extend(actions(req,data,sources.BASE+path))
            elif key in ("annual","quarterly","cash","balance"):
                data=statements(data)
            evidence[key]=dict(source=sources.BASE+path,params=params,received=p.now(),data=data,units_in=str(units))
        except (HTTPException,KeyError,IndexError,ArithmeticError,TypeError,ValueError,AttributeError) as exc:
            missing[key]=exc.detail if isinstance(exc,HTTPException) else "Unrecognized provider schema"
        await asyncio.sleep(.3)
    check(evidence,"No verified company response",502)
    if facts:
        await asyncio.to_thread(intel.ingest,intel.Batch(items=facts))
    series={k:trends(evidence[k]["data"]) for k in ("annual","quarterly") if k in evidence}
    return await asyncio.to_thread(tape.report,"COMPANY",dict(request=req.model_dump(),evidence=evidence,
        unavailable=missing,trends=series,imported_facts=len(facts)))


@router.post("/membership/sync")
async def membership():
    from scripts.public_catalog import MEMBERS,PINS,periods
    path=f"/{MEMBERS}/{PINS[MEMBERS]}/index_history/data/index_membership_history.csv"
    try:
        async with httpx.AsyncClient(base_url="https://raw.githubusercontent.com",trust_env=False,timeout=15) as client:
            raw=await p.read(client,path,limit=12_000_000)
        parsed=await asyncio.to_thread(periods,raw)
    except (httpx.HTTPError,TimeoutError,ValueError,KeyError):
        raise HTTPException(502,"Membership history unavailable") from None
    return await asyncio.to_thread(tape.report,"MEMBERSHIP",dict(intervals=parsed,revision=PINS[MEMBERS]))


@router.get("/membership")
def members(day:str):
    start,_=sources.span(day,day,1)
    row=db.one("SELECT id FROM desk_report WHERE kind='MEMBERSHIP' ORDER BY rowid DESC LIMIT 1")
    check(row,"Synchronize membership history first",404)
    data=tape.saved(row["id"])
    eligible,uncertain=[],[]
    for name,intervals in data["intervals"].items():
        if any(a<=start.isoformat() and (not b or start.isoformat()<b) for a,b,_ in intervals):
            eligible.append(name)
        elif any(b==start.isoformat() for _,b,_ in intervals):
            uncertain.append(name)
    return dict(day=day,symbols=sorted(eligible),boundary_review=uncertain,source=row["id"],
                coverage="Reconstructed membership only. No price or listing continuity inferred.")


@router.post("/nse/activity")
async def activity(day:str):
    when,_=sources.span(day,day,1)
    check(when<datetime.now(IST).date(),"Select a completed exchange date")
    path="/products/content/sec_bhavdata_full_"+when.strftime("%d%m%Y")+".csv"
    base="https://nsearchives.nseindia.com"
    facts=[]
    try:
        async with httpx.AsyncClient(base_url=base,trust_env=False,timeout=15) as client:
            raw=await p.read(client,path,limit=8_000_000)
        for record in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
            r={k.strip():v.strip() for k,v in record.items()}
            if r["SERIES"]!="EQ" or not r["DELIV_QTY"].isdigit() or not valid_symbol("NSE",r["SYMBOL"]):
                continue
            check(datetime.strptime(r["DATE1"],"%d-%b-%Y").date()==when,"Unexpected delivery date",409)
            facts.append(intel.Fact(venue="NSE",symbol=r["SYMBOL"],kind="DELIVERY",source=base+path,
                title="NSE EQ delivery "+day,published=datetime.combine(when+timedelta(days=1),datetime.min.time(),IST).isoformat(),
                values=dict(traded=int(r["TTL_TRD_QNTY"]),delivered=int(r["DELIV_QTY"]))))
        check(facts,"No usable delivery records",502)
    except (httpx.HTTPError,TimeoutError,KeyError,ValueError,csv.Error,AttributeError):
        raise HTTPException(502,"Daily report unavailable or schema changed") from None
    return await asyncio.to_thread(intel.ingest,intel.Batch(items=facts))


@router.post("/nse/flows")
async def flows():
    url="https://www.nseindia.com/api/fiidiiTradeReact"
    try:
        async with httpx.AsyncClient(base_url="https://www.nseindia.com",trust_env=False,timeout=10) as client:
            rows=json.loads(await p.read(client,"/api/fiidiiTradeReact",limit=256000))
        items={x["category"].split("/")[0].strip().upper():x for x in rows}
        f,d=items["FII"],items["DII"]
        check(f["date"]==d["date"],"Inconsistent flow dates",409)
        day=datetime.strptime(f["date"],"%d-%b-%Y").replace(tzinfo=IST)
        release=min(datetime.now(IST),day+timedelta(days=1))
        check(day<=release,"Unexpected flow date",409)
        fact=intel.Fact(venue="NSE",symbol="*",kind="FLOWS",source=url,title="Provisional FII and DII · "+f["date"],
            published=release.isoformat(),values=dict(fii_net=float(f["netValue"]),dii_net=float(d["netValue"])))
        return await asyncio.to_thread(intel.ingest,intel.Batch(items=[fact]))
    except (httpx.HTTPError,TimeoutError,TypeError,ValueError,KeyError,AttributeError):
        raise HTTPException(502,"Flow feed unavailable. Import dated exchange evidence.") from None


class BseDay(sources.Stock):
    venue: Literal["BSE"]
    day: str


def bse_equity(req,raw):
    """Official final daily bhavcopy. Never manufacture intraday candles."""
    rows=[r for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"),newline=""))
          if r["ISIN"]==req.isin and r["TckrSymb"]==req.symbol and r["TradDt"]==req.day
          and r["Src"]=="BSE" and r["Sgmt"]=="CM" and r["FinInstrmTp"]=="STK"]
    check(len(rows)==1,"No unique BSE cash security for that date and ISIN",409)
    row=rows[0]
    from .contracts import units
    prices={k:units(row[k],100) for k in ("OpnPric","HghPric","LwPric","ClsPric","PrvsClsgPric")}
    check(prices["LwPric"]<=prices["OpnPric"]<=prices["HghPric"],"Invalid BSE range",409)
    return dict(code=row["FinInstrmId"],series=row["SctySrs"],prices_paise=prices,
                volume=units(row["TtlTradgVol"],1,zero=True))


@router.post("/archive/bse-day")
async def bse_day(req:BseDay):
    from hashlib import sha256
    day,_=sources.span(req.day,req.day,1)
    check(day<datetime.now(IST).date(),"Select a completed BSE date")
    url="https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_"+day.strftime("%Y%m%d")+"_F_0000.csv"
    await asyncio.to_thread(p.throttle,"bse-daily",1500)
    try:
        async with httpx.AsyncClient(trust_env=False,timeout=12,follow_redirects=False) as client:
            raw=await p.read(client,url,limit=8000000)
        received=p.now()
        data=await asyncio.to_thread(bse_equity,req,raw)
    except (httpx.HTTPError,TimeoutError,UnicodeError,csv.Error,KeyError,ValueError):
        raise HTTPException(502,"BSE daily archive unavailable or invalid") from None
    return await asyncio.to_thread(tape.report,"BSE_DAILY",dict(request=req.model_dump(),source=url,
        sha256=sha256(raw).hexdigest(),received=received,reference_only=True,**data))



@router.post("/nse/announcements")
async def exchange_announcements():
    """Try the exchange first. Preserve publication and receipt time separately."""
    from scripts.public_catalog import NSE_ARCHIVE, NSE_RSS, PINS, event_rows
    from hashlib import sha256
    from xml.etree.ElementTree import ParseError
    archive = (f"https://raw.githubusercontent.com/{NSE_ARCHIVE}/{PINS[NSE_ARCHIVE]}"
               "/public/data/announcements.json")
    failures = []
    for key, url in (("nse-rss", NSE_RSS), ("announcements", archive)):
        try:
            async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False) as client:
                raw = await p.read(client, url, limit=12_000_000)
            received = p.now()
            rows = sorted(dict.fromkeys(event_rows(raw, key, url)),
                          key=lambda x: intel.timestamp(x[4]), reverse=True)
            items = []
            for _, symbol, _, title, published, link in rows:
                if len(items) == 5000:
                    break
                if intel.timestamp(published) > received or symbol and not valid_symbol("NSE", symbol):
                    continue
                if len(title.strip()) < 3 or len(link) > 1024:
                    continue
                items.append(intel.Fact(venue="NSE", symbol=symbol or "*", kind="NEWS",
                    published=published, source=link, title=title[:300],
                    reliability="EXCHANGE" if key == "nse-rss" else "AGGREGATOR"))
            if not items:
                raise ValueError("No eligible announcements")
        except (httpx.HTTPError, TimeoutError, HTTPException, ParseError, ValueError, TypeError,
                OverflowError, KeyError, AttributeError):
            failures.append(key)
            continue
        feed = dict(feed_url=url, feed_sha256=sha256(raw).hexdigest(), archival=key != "nse-rss")
        result = await asyncio.to_thread(intel.ingest, intel.Batch(items=items), feed=feed)
        return await asyncio.to_thread(tape.report, "DATA_IMPORT", dict(
            provider=key, url=url, sha256=feed["feed_sha256"], received=received,
            latest_publication=items[0].published, inspected=len(items), added=result["added"],
            archival=key != "nse-rss", unavailable={k: "Unavailable" for k in failures}))
    raise HTTPException(502, "No verified announcements from the exchange or pinned archive")
