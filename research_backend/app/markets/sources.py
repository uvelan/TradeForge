"""Fixed-host, read-only market data. Provider identity never changes during a capture."""
import asyncio
import json
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import quote, urlsplit

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import Field

from .. import db
from . import calendar, history, providers as p, tape
from .contracts import IST, Input, Instrument, Session, canonical, check, timestamp

router = APIRouter()
BASE = "https://api.upstox.com"


def token():
    value = p.env("UPSTOX_ACCESS_TOKEN")
    check(value, "Set up Upstox in India → Settings.",503)
    return value


async def fetch(path, params=None, *, public=False):
    headers = {"Accept":"application/json"}
    if not public:
        access = token()
        headers["Authorization"]="Bearer "+access
    try:
        async with httpx.AsyncClient(base_url=BASE,headers=headers,timeout=12,
                                     trust_env=False,follow_redirects=False) as client:
            data = json.loads(await p.read(client,path,params=params,limit=8_000_000))
            if not public:
                check(access == p.env("UPSTOX_ACCESS_TOKEN"), "Upstox token changed. Retry the request.", 409)
            check(data["status"]=="success" and data.get("data") is not None,"No usable provider data",502)
            return data["data"]
    except httpx.HTTPStatusError as exc:
        code=exc.response.status_code
        if not public and code in (401, 403):
            raise HTTPException(403, "Upstox denied access. Check the token, expiry and data permissions.") from None
        raise HTTPException(429 if code==429 else 502, f"Data service HTTP {code}") from None
    except (httpx.HTTPError,KeyError,TypeError,ValueError,TimeoutError):
        raise HTTPException(502,"Data provider unavailable or invalid response") from None


class Stock(Instrument):
    isin: str = Field(pattern=r"^IN[A-Z0-9]{9}[0-9]$")

    @property
    def key(self):
        check(self.venue in ("NSE","BSE"),"Choose Indian cash equities")
        return self.venue+"_EQ|"+self.isin


async def market_quotes(assets):
    keys = {asset.key:asset for asset in assets}
    data = await fetch("/v2/market-quote/quotes",{"instrument_key":",".join(keys)})
    received=p.now()
    results=[]
    try:
        for raw in data.values():
            asset=keys[raw["instrument_token"]]
            check(raw["symbol"]==asset.symbol,"Instrument and ISIN mismatch",409)
            def top(side):
                level=raw["depth"][side][0]
                return (level["price"],int(level["quantity"])) if level["quantity"]>0 else (None,0)
            bid,bq=top("buy")
            ask,aq=top("sell")
            q=p.normalized(asset,timestamp(raw["timestamp"]),received,bid,ask,raw["last_price"],raw["volume"])
            results.append(dict(q,buy_qty=bq,sell_qty=aq,mode="UPSTOX_SNAPSHOT"))
    except (KeyError,IndexError,ValueError,TypeError,AttributeError):
        raise HTTPException(502,"Incomplete instrument or depth response") from None
    check(sorted(x.symbol for x in assets)==sorted(q["symbol"] for q in results),
          "Provider did not return every selected instrument",502)
    return results


async def stream(spec):
    if spec.source=="UPSTOX":
        assets=[Stock(venue=spec.venue,symbol=s,isin=spec.isins[s]) for s in spec.symbols]
        while True:
            yield await market_quotes(assets)
            await asyncio.sleep(2)
    else:
        from websockets.asyncio.client import connect
        from websockets.exceptions import WebSocketException
        names={s[:3]+"/"+s[3:]:s for s in spec.symbols}
        url="wss://ws.twelvedata.com/v1/quotes/price?apikey="+quote(p.env("TWELVE_DATA_KEY"),safe="")
        try:
            async with connect(url,proxy=None,open_timeout=8,close_timeout=2,max_size=65536) as socket:
                await socket.send(canonical(dict(action="subscribe",params=dict(symbols=",".join(names)))))
                while True:
                    raw=json.loads(await asyncio.wait_for(socket.recv(),25),parse_float=Decimal)
                    if raw["event"]=="subscribe-status":
                        check(raw.get("status")=="ok" and not raw.get("fails"),"Check FX subscription",403)
                        continue
                    if raw["event"]=="heartbeat":
                        yield []
                        continue
                    check(raw["event"]=="price" and raw["symbol"] in names,"Unexpected FX response",502)
                    inst=Instrument(venue="FX",symbol=names[raw["symbol"]])
                    def rounded(value):
                        if value is None:
                            return None
                        return Decimal(str(value)).quantize(Decimal(1)/inst.scale)
                    q=p.normalized(inst,int(raw["timestamp"])*1000,p.now(),
                                   rounded(raw.get("bid")),rounded(raw.get("ask")),rounded(raw.get("price")))
                    yield [dict(q,mode="TWELVE_DATA")]
        except (WebSocketException,TimeoutError,ValueError,TypeError,OSError,KeyError):
            raise HTTPException(502,"FX stream unavailable") from None


@router.post("/calendar/sync")
async def sync_calendar(day:str):
    try:
        when=date.fromisoformat(day)
    except ValueError:
        raise HTTPException(422,"Invalid session date") from None
    day=when.isoformat()
    path="/v2/market/timings/"+day
    data=await fetch(path,public=True)
    check(isinstance(data,list),"Unexpected schedule response",502)
    result=[]
    for venue in ("NSE","BSE"):
        rows=[r for r in data if r.get("exchange")==venue]
        check(len(rows)<=1,"Multiple sessions require a reviewed calendar",409)
        hours={}
        if rows:
            start,end=[datetime.fromtimestamp(rows[0][k]/1000,IST) for k in ("start_time","end_time")]
            check(start.date()==end.date()==when and not (start.second or end.second or
                  start.microsecond or end.microsecond),"Unverified session boundaries",409)
            hours=dict(start=start.strftime("%H:%M"),end=end.strftime("%H:%M"))
        else:
            holidays=await fetch("/v2/market/holidays/"+day,public=True)
            check(any(r.get("date")==day and venue in r.get("closed_exchanges",[]) for r in holidays)
                  or when.weekday()>=5 and bool(data),"No explicit exchange schedule",409)
        item = calendar.Override(venue=venue,day=day,closed=not rows,reference=BASE+path,**hours)
        result.append(calendar.upstox_hours(item))
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for change in result:
            conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",
                         ("auto-day/"+change.venue+"/"+day,canonical(change.model_dump())))
    return result


class HistoryRange(Stock):
    registry_id: str | None = Field(default=None,pattern="^[a-f0-9]{64}$")
    start: str
    end: str
    recover: bool = False


def span(start,end,limit):
    try:
        a,b=date.fromisoformat(start),date.fromisoformat(end)
    except ValueError:
        raise HTTPException(422,"Use ISO calendar dates") from None
    check(a.isoformat()==start and b.isoformat()==end and 0<=(b-a).days<limit and b<=datetime.now(IST).date(),"Invalid or excessive date range")
    return a,b


def store_days(req,rows,start,end):
    groups=defaultdict(list)
    for item in rows:
        check(isinstance(item,list) and len(item)>=6,"Unexpected history response",502)
        when=datetime.fromtimestamp(timestamp(item[0])/1000,IST).date()
        check(start<=when<=end,"History outside requested dates",409)
        groups[when].append(item[:6])
    output=[]
    for offset in range((end-start).days+1):
        when=start+timedelta(days=offset)
        spec=Session(venue=req.venue,symbol=req.symbol,day=when.isoformat())
        row=dict(day=spec.day)
        output.append(row)
        if when not in groups:
            schedule=calendar.schedule(req.venue,when)
            if schedule and schedule.closed:
                row.update(status="CLOSED",reference=schedule.reference)
            else:
                row.update(status="NO_DATA")
            continue
        try:
            cutoff=p.now()
            bars=history.normalize(spec,sorted(groups[when],key=lambda b:timestamp(b[0])),cutoff)
            for old in db.rows("""SELECT id FROM market_hours WHERE venue=? AND symbol=?
                    AND day=? AND provider='UPSTOX' ORDER BY rowid DESC LIMIT 1""",
                    (req.venue,req.symbol,spec.day)):
                original=history.read(old["id"],inspection=True)
                bars=history.extend_cash(original,req.key,bars)
            session=history.publish(spec,"UPSTOX","TRADE",req.key,bars,cutoff)
            row.update(id=session["id"],missing=session["missing"],
                       status="CONFLICT" if session.get("quarantined") else "READY" if not session["missing"] and session["through"]==session["end"] else "PARTIAL")
        except HTTPException as exc:
            row.update(status="REJECTED",reason=exc.detail)
    return output


@router.post("/archive/india")
async def india(req: HistoryRange):
    start,end=span(req.start,req.end,3660)
    check(start>=date(2022,1,1) and end<datetime.now(IST).date(),"Use historical dates from 2022 through yesterday")
    if req.recover:
        check((end-start).days<90 and p.configured(req.venue),"Recovery requires Kite and up to 90 days")
    # A historical symbol may have disappeared from the current instrument master.
    # Validate the entire page and never map a retired symbol through a current Kite token.
    if req.registry_id:
        from . import acquisition
        mappings=await asyncio.to_thread(acquisition.active,req.registry_id,req.venue,req.start,req.end)
        check(mappings.get(req.symbol,{}).get("isin")==req.isin,"No matching listing for this page",409)
        check(not req.recover,"Historical registers require ISIN-addressed history. Disable Kite recovery.",409)
    try:
        if not req.registry_id:
            await market_quotes([req])
    except HTTPException as exc:
        if exc.status_code==409 or not req.recover or not p.configured(req.venue):
            raise
        # In a provider outage the secondary adapter resolves its own instrument.
        return await recover(req,[],start,end)
    rows=[]
    while start<=end:
        last=min(end,start+timedelta(days=26))
        try:
            data=await fetch(f"/v3/historical-candle/{quote(req.key,safe='')}/minutes/1/{last}/{start}")
            rows.extend(await asyncio.to_thread(store_days,req,data["candles"],start,last))
        except (HTTPException,KeyError,TypeError,ValueError) as exc:
            rows.append(dict(start=str(start),end=str(last),status="UNAVAILABLE",
                             reason=exc.detail if isinstance(exc,HTTPException) else "Invalid candle batch"))
            if isinstance(exc,HTTPException) and exc.status_code in (429,503):
                break
        start=last+timedelta(days=1)
        if start<=end:
            await asyncio.sleep(.55)
    if req.recover:
        return await recover(req,rows,*span(req.start,req.end,3660))
    return await asyncio.to_thread(tape.report,"DATA_IMPORT",dict(request=req.model_dump(),rows=rows,
        complete=start>end and all(r["status"] in ("READY","CLOSED") for r in rows)))


class Compare(Input):
    left: str = Field(pattern="^[a-f0-9]{64}$")
    right: str = Field(pattern="^[a-f0-9]{64}$")
    tolerance: int = Field(ge=0,le=10000,default=0)


@router.post("/archive/compare")
def compare(req: Compare):
    a,b=(history.read(k,inspection=True) for k in (req.left,req.right))
    check(a["id"]!=b["id"] and all(a.get(k)==b.get(k) for k in ("venue","symbol","day","basis","scale","start","segments")),
          "Choose different revisions and identical session, price basis and coverage")
    left,right=({r[0]:r[1:] for r in day["bars"]} for day in (a,b))
    overlap=sorted(left.keys()&right.keys())
    check(overlap,"No overlapping bars")
    errors=[(t,max(abs(x-y) for x,y in zip(left[t][:4],right[t][:4]))) for t in overlap]
    mismatches=[r for r in errors if r[1]>req.tolerance]
    through=max(a["through"],b["through"])
    minutes=sum(max(0,min(y,through)-x)//60000 for x,y in a.get("segments",[[a["start"],through]]))
    return tape.report("CROSS_CHECK",dict(request=req.model_dump(),overlap=len(overlap),
        providers=[a["provider"],b["provider"]],sources=[a["source"],b["source"]],
        left_only=len(left)-len(overlap),right_only=len(right)-len(overlap),
        missing_either=minutes-len(overlap),
        max_price_difference=max(d for _,d in errors),mismatches=len(mismatches),examples=mismatches[:20],
        volume_differences=sum(left[t][4]!=right[t][4] for t in overlap)))


async def recover(req,rows,start,end):
    check((end-start).days<90,"Recovery is limited to 90 calendar days")
    check(p.configured(req.venue),"Recovery needs the secondary Kite data connection",503)
    primary={r["day"]:r for r in rows if "day" in r}
    results=[]
    for i in range((end-start).days+1):
        day=(start+timedelta(days=i)).isoformat()
        base=primary.get(day,{})
        item=dict(day=day,primary=base.get("id"))
        results.append(item)
        schedule=await asyncio.to_thread(calendar.schedule,req.venue,date.fromisoformat(day))
        if schedule and schedule.closed and base.get("status") in (None,"CLOSED","NO_DATA"):
            item.update(status="CLOSED",reference=schedule.reference)
            continue
        if base.get("status")=="CONFLICT":
            item.update(status="CONFLICT")
            continue
        if base.get("status")=="READY":
            item.update(status="READY",id=base["id"])
            continue
        try:
            secondary,=await tape.backfill(tape.Range(venue=req.venue,symbols=[req.symbol],start=day,end=day))
            item.update(status=secondary["status"],secondary=secondary.get("id"))
            if base.get("id") and secondary.get("id"):
                proof=await asyncio.to_thread(compare,Compare(left=base["id"],right=secondary["id"]))
                item.update(comparison=proof["id"])
                if proof["mismatches"] or proof["volume_differences"]:
                    item["status"]="CONFLICT"
                    continue
            if secondary["status"] in ("READY","CACHED"):
                item.update(status="RECOVERED",id=secondary["id"])
        except HTTPException as exc:
            item.update(status="UNAVAILABLE",reason=exc.detail)
    return await asyncio.to_thread(tape.report,"RECOVERY",dict(request=req.model_dump(),rows=results,
         primary_results=rows,complete=all(r["status"] in ("READY","RECOVERED","CLOSED") for r in results)))



class CalendarBatch(Input):
    days: list[calendar.Override] = Field(min_length=1, max_length=366)


@router.post("/calendar/import")
def import_calendar(req: CalendarBatch):
    """Pin explicit local schedules. No implicit weekdays or manual overrides."""
    changes = sorted(req.days, key=lambda item: item.day)
    venue = changes[0].venue
    first = date.fromisoformat(changes[0].day)
    def cited(value):
        try:
            url = urlsplit(value)
            return (url.scheme == "https" and url.hostname and url.username is None
                    and url.port != 0 and not url.netloc.endswith(":") and "\\" not in value
                    and url.password is None and not any(c.isspace() for c in value))
        except ValueError:
            return False

    check(all(item.venue == venue and (date.fromisoformat(item.day) - first).days == i
              and not (item.closed and item.breaks) and cited(item.reference)
              for i, item in enumerate(changes)),
          "Use one venue, a cited HTTPS notice per day and contiguous dates including closures")
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for item in changes:
            conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",
                         ("auto-day/" + venue + "/" + item.day, canonical(item.model_dump())))
    return tape.report("CALENDAR", dict(venue=venue, start=changes[0].day, end=changes[-1].day,
                                        days=req.model_dump()["days"], manual_priority=True))
