"""Point-in-time research inputs, public notices, cross-sectional screens and event windows."""

import asyncio
import json
import math
from collections import defaultdict
from datetime import datetime
from email.utils import parsedate_to_datetime
from statistics import mean, median, stdev
from typing import Literal
from urllib.parse import urlparse
from xml.etree import ElementTree

import httpx
from fastapi import HTTPException
from pydantic import Field, model_validator

from .. import db
from . import providers as p, tape, history
from .contracts import IST, Input, Venue, canonical, check, digest, timestamp, valid_symbol
from .filing_import import XMLSecurityError, parse_safe_xml


class Fact(Input):
    venue: Venue
    symbol: str
    kind: Literal["NEWS","EVENT","FINANCIAL","FLOWS","DELIVERY","SPLIT","CONSENSUS","EARNINGS","MACRO","RIGHTS","DIVIDEND"]
    published: str
    source: str = Field(max_length=1024)
    title: str = Field(min_length=3,max_length=300)
    sector: str = Field(default="",max_length=60)
    occurs: str | None = None
    period: str | None = Field(default=None, max_length=24)
    currency: str | None = Field(default=None,pattern="^[A-Z]{3}$")
    frequency: Literal["ANNUAL","QUARTERLY","TTM"] | None = None
    scope: Literal["STANDALONE","CONSOLIDATED"] | None = None
    reliability: Literal["ISSUER","EXCHANGE","AGGREGATOR","UNVERIFIED"] | None = None
    materiality: Literal["LOW","MEDIUM","HIGH"] | None = None
    values: dict[str,float] = Field(default_factory=dict,max_length=30)

    @model_validator(mode="after")
    def check_fields(self):
        url = urlparse(self.source)
        if url.scheme!="https" or not url.hostname or url.username or url.password:
            raise ValueError("Use a public HTTPS reference")
        if self.symbol!="*" and not valid_symbol(self.venue,self.symbol):
            raise ValueError("Invalid fact symbol")
        if self.symbol=="*" and self.kind not in ("NEWS","EVENT","FLOWS","MACRO"):
            raise ValueError("Instrument-specific input required")
        if self.kind in ("CONSENSUS","EARNINGS"):
            if not (self.period and self.currency and self.scope and self.occurs):
                raise ValueError("Specify period, currency, statement scope and release instant")
            if self.kind=="EARNINGS" and timestamp(self.published)<timestamp(self.occurs):
                raise ValueError("Result cannot precede release")
        if self.kind in ("SPLIT","EVENT","RIGHTS","DIVIDEND") and not self.occurs:
            raise ValueError("Include the effective timestamp")
        if self.occurs:
            timestamp(self.occurs)
        fields = {
            "RIGHTS":"old offered price_paise prior_close_paise","DIVIDEND":"cash_paise prior_close_paise",
            "CONSENSUS":"eps", "EARNINGS":"eps",
            "FINANCIAL":"fcf market_cap ev ebitda debt cash roic1 roic2 roic3",
            "DELIVERY":"delivered traded", "SPLIT":"old new", "FLOWS":"fii_net dii_net",
        }
        if any(len(k)>48 or not math.isfinite(v) or abs(v)>1e18 for k,v in self.values.items()):
            raise ValueError("Invalid value")
        if any(k not in self.values for k in fields.get(self.kind,"").split()):
            raise ValueError("Missing fields for " + self.kind)
        if self.kind in ("RIGHTS","DIVIDEND"):
            if self.venue=="FX" or self.currency!="INR" or not all(
                    0<x<=10**12 and x.is_integer() for x in self.values.values()):
                raise ValueError("Require positive whole paise and share counts for Indian actions")
            if self.values.get("cash_paise",self.values.get("price_paise"))>=self.values["prior_close_paise"]:
                raise ValueError("Review action direction and prior close")
        if self.kind=="DELIVERY" and not 0<=self.values["delivered"]<=self.values["traded"]:
            raise ValueError("Invalid delivery quantities")
        if self.kind=="SPLIT" and not all(0<self.values[k]<=100000 and self.values[k].is_integer()
                                        for k in ("old","new")):
            raise ValueError("Invalid share ratio")
        return self


class Batch(Input):
    items: list[Fact] = Field(min_length=1,max_length=5000)


def ingest(batch, *, feed=None):
    now = p.now()
    with db.transaction() as conn:
        for fact in batch.items:
            known = timestamp(fact.published)
            check(known<=now,"Publication is in the future")
            body = fact.model_dump()
            if feed:
                body.update(feed)
            # Preserve identifiers of pre-migration inputs.
            for field in ("currency","period","scope","frequency","reliability","materiality"):
                if body[field] is None:
                    body.pop(field)
            conn.execute("INSERT OR IGNORE INTO desk_fact VALUES(?,?,?,?,?,?,?)",
                         (digest(body),fact.venue,fact.symbol,fact.kind,known,canonical(body),now))
        return {"added":conn.total_changes}


async def notices():
    items = []
    try:
        async with httpx.AsyncClient(base_url="https://rbi.org.in", timeout=8, trust_env=False) as client:
            for path in ("/pressreleases_rss.xml","/notifications_rss.xml"):
                data = await p.read(client,path,limit=2000000)
                try:
                    root = parse_safe_xml(data, max_bytes=2_000_000)
                except XMLSecurityError:
                    raise HTTPException(422, "Invalid RSS") from None
                for node in root.iter("item"):
                    try:
                        dt = parsedate_to_datetime(node.findtext("pubDate",""))
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=IST)
                        source = node.findtext("link","").strip()
                        if urlparse(source).hostname not in ("www.rbi.org.in","rbi.org.in"):
                            continue
                        for venue in ("NSE","BSE"):
                            items.append(Fact(venue=venue, symbol="*",kind="NEWS",source=source,
                                title=node.findtext("title","").strip()[:300],published=dt.isoformat()))
                    except (TypeError,ValueError,OverflowError):
                        continue
    except (ElementTree.ParseError,httpx.HTTPError,TimeoutError):
        raise HTTPException(502,"RBI feed unavailable. Use cited imports.") from None
    check(items,"No usable RBI notices",502)
    return await asyncio.to_thread(ingest,Batch(items=items[:5000]))


def ratio(a,b,factor=1):
    return round(a*factor/b,3) if b>0 else None


def fundamentals(v):
    metrics=dict(fcf_yield=ratio(v["fcf"],v["market_cap"],100), ev_ebitda=ratio(v["ev"],v["ebitda"]),
                net_debt=ratio(v["debt"]-v["cash"],v["ebitda"]),
                roic=round((v["roic1"]+v["roic2"]+v["roic3"])/3,3),
                 roic_delta=round(v["roic3"]-v["roic1"],3))
    for name in ("promoter_pct","pledged_pct","debt_due_12m","refinancing_gap","roic1","roic2","roic3","interest_cover","near_term_debt_over_cash","margin","margin_change_pp"):
        if name in v:
            metrics[name]=round(v[name],3)
    return metrics


def facts(venue,at,kind=None,symbol=None,*,clock="RECEIVED",limit=20000):
    sql = "SELECT * FROM desk_fact WHERE venue=? AND known<=?"
    args = [venue,at]
    check(clock in ("RECEIVED","PUBLISHED"), "Invalid evidence clock")
    if clock == "RECEIVED":
        sql += " AND received<=?"
        args.append(at)
    if kind:
        sql+=" AND kind=?"
        args.append(kind)
    if symbol:
        sql+=" AND symbol IN (?, '*')"
        args.append(symbol)
    check(1<=limit<=20000,"Invalid evidence limit")
    rows = db.rows(sql+" ORDER BY known DESC,received DESC,id DESC LIMIT ?",(*args,limit))
    return [dict(json.loads(r["payload"]),known=r["known"],received=r["received"],id=r["id"]) for r in rows]


def latest_facts(venue, kind, at,frequency=None,scope=None):
    # Rank only visible facts. Page by symbol so a busy issuer cannot evict peers.
    after=""
    while True:
        page=db.rows("""WITH ranked AS (
            SELECT id,symbol,row_number() OVER (PARTITION BY symbol
                ORDER BY known DESC,received DESC,id DESC) n
            FROM desk_fact WHERE venue=? AND kind=? AND symbol>? AND known<=? AND received<=?
            AND (? IS NULL OR json_extract(payload,'$.frequency')=?)
            AND (? IS NULL OR json_extract(payload,'$.scope')=?))
            SELECT f.* FROM ranked JOIN desk_fact f USING(id)
            WHERE n=1 ORDER BY ranked.symbol LIMIT 500""",(venue,kind,after,at,at,frequency,frequency,scope,scope))
        for row in page:
            yield dict(json.loads(row["payload"]),id=row["id"],received=row["received"])
        if len(page)<500:
            return
        after=page[-1]["symbol"]


def cohort(f):
    return tuple(f.get(k) for k in ("sector","frequency","period","scope","currency"))


def trends(venue,symbol,at):
    output=[]
    for kind,target in (("DELIVERY",symbol),("FLOWS","*")):
        rows=db.rows("""WITH dated AS (
            SELECT *,row_number() OVER (PARTITION BY (known+19800000)/86400000
                ORDER BY known DESC, received DESC, id DESC) AS n
            FROM desk_fact WHERE venue=? AND kind=? AND symbol=? AND known<=? AND received<=?)
            SELECT id,payload,known FROM dated WHERE n=1 ORDER BY known DESC LIMIT 20""",
            (venue,kind,target,at,at))
        series=[]
        for row in reversed(rows):
            item=json.loads(row["payload"])
            v=item["values"]
            values=dict(delivery_pct=ratio(v["delivered"],v["traded"],100)) if kind=="DELIVERY" else {
                k:v[k] for k in ("fii_net","dii_net")}
            series.append(dict(id=row["id"],published=item["published"],values=values,currency=item.get("currency")))
        if series:
            output.append(dict(kind=kind,observations=series))
    return output


def enrich(rows,venue,at,frequency=None,statement=None):
    latest={f["symbol"]:f for f in latest_facts(venue,"FINANCIAL",at,frequency,statement)}
    deliveries={f["symbol"]:f["values"] for f in latest_facts(venue,"DELIVERY",at)}
    news={r["symbol"]:r["n"] for r in db.rows("""SELECT symbol,count(DISTINCT
        CASE WHEN json_extract(payload,'$.title') IS NULL THEN id ELSE
        json_array(lower(trim(json_extract(payload,'$.title'))),(known+19800000)/86400000,
                   json_extract(payload,'$.occurs'),json_extract(payload,'$.values')) END) n FROM desk_fact
        WHERE venue=? AND kind='NEWS' AND known BETWEEN ? AND ? AND received<=?
        AND coalesce(json_extract(payload,'$.archival'),0)=0
        GROUP BY symbol""",(venue,at-86400000,at,at))}
    peers = defaultdict(dict)
    for s,fact in latest.items():
        value = fundamentals(fact["values"])["ev_ebitda"]
        if value is not None and fact["sector"]:
            peers[cohort(fact)][s] = value
    for row in rows:
        s = row["symbol"]
        f = latest.get(s)
        d = deliveries.get(s)
        row.update(sector=f["sector"] if f and f["sector"] else "Unclassified",news=news.get(s,0),
                   delivery=ratio(d["delivered"],d["traded"],100) if d else None)
        if f:
            values = [v for k,v in peers[cohort(f)].items() if k!=s]
            row.update(**fundamentals(f["values"]),peer_median=median(values) if values else None,
                       source=f["source"],period=f.get("period"),frequency=f.get("frequency"),
                       scope=f.get("scope"),currency=f.get("currency"),published=f["published"],peer_count=len(values),fact_id=f["id"],received=f["received"])
    return rows


class Screen(Input):
    venue: Literal["NSE","BSE"]
    frequency: Literal["ANNUAL","QUARTERLY","TTM"] | None = None
    statement: Literal["STANDALONE","CONSOLIDATED"] | None = None
    scope: Literal["LOCAL","WATCH","ALL"]
    symbols: list[str] = Field(default_factory=list,max_length=12)


def local_rows(venue):
    query = """WITH ranked AS (
      SELECT id,symbol,day,row_number() OVER (PARTITION BY symbol,day ORDER BY rowid DESC) AS revision
      FROM market_hours WHERE venue=? AND basis='TRADE' AND missing=0
       AND json_extract(payload,'$.through')=json_extract(payload,'$.end')
       AND NOT EXISTS (SELECT 1 FROM cash_revision r WHERE r.id=market_hours.id AND blocked=1)),
      recent AS (SELECT *,row_number() OVER (PARTITION BY symbol ORDER BY day DESC) AS n
        FROM ranked WHERE revision=1)
      SELECT id,symbol FROM recent WHERE n<=6 ORDER BY symbol,n"""
    values = defaultdict(list)
    for row in db.rows(query,(venue,)):
        bars = history.read(row["id"])["bars"]
        values[row["symbol"]].append((bars[-1][0],bars[-1][4],sum(b[5] for b in bars),bars[0][1]))
    latest = max((v[0][0] for v in values.values()),default=0)
    result = []
    for s,v in values.items():
        at,last,volume,opening = v[0]
        if (latest+19800000)//86400000 != (at+19800000)//86400000:
            continue
        close = v[1][1] if len(v)>1 else None
        base = median([b[2] for b in v[1:]]) if len(v)>1 else 0
        result.append(dict(symbol=s,at=at,last=last/100,volume=volume,
                     change=ratio(last-close,close,100) if close else None,
                     gap=ratio(opening-close,close,100) if close else None,relative=ratio(volume,base)))
    return result,min(p.now(),latest+60000)


async def screen(req):
    if req.scope=="LOCAL":
        rows, cutoff = await asyncio.to_thread(local_rows,req.venue)
        return dict(at=cutoff,missing=0,rows=await asyncio.to_thread(enrich,rows,req.venue,cutoff,req.frequency,req.statement))
    async with p.client(req.venue) as client:
        names = await p.universe(client,req.venue)
        watch = sorted(names) if req.scope=="ALL" else req.symbols
        check(watch and all(s in names for s in watch),"No valid cash universe")
        keys = [req.venue+":"+s for s in watch]
        if req.venue=="NSE":
            keys += ["NSE:NIFTY 50","NSE:NIFTY BANK","NSE:NIFTY IT","NSE:NIFTY AUTO","NSE:NIFTY PHARMA"]
        rows = []
        for i in range(0,len(keys),150):
            if i:
                await asyncio.sleep(1.1)
            await asyncio.to_thread(p.throttle,"kite-quote",1050)
            quotes = await p.get(client,"/quote",[("i",k) for k in keys[i:i+150]])
            for k in keys[i:i+150]:
                q = quotes.get(k)
                if not q or not q.get("timestamp") or not q.get("last_price"):
                    continue
                s = k.split(":",1)[1]
                close = q["ohlc"]["close"]
                rows.append(dict(symbol=s, name=names[s][2] if s in names else s,index=s not in names,
                    at=timestamp(q["timestamp"],IST),last=float(q["last_price"]), volume=q.get("volume"),
                    change=ratio(q["last_price"]-close,close,100),
                    gap=ratio(q["ohlc"]["open"]-close,close,100)))
    cutoff = p.now()
    return dict(at=cutoff,missing=len(keys)-len(rows),rows=await asyncio.to_thread(enrich,rows,req.venue,cutoff,req.frequency,req.statement))


def surprise(result):
    release=timestamp(result["occurs"])
    row=db.one("""SELECT id,payload,known,received FROM desk_fact
        WHERE venue=? AND symbol=? AND kind='CONSENSUS' AND known<? AND received<?
        AND json_extract(payload,'$.period')=? AND json_extract(payload,'$.currency')=?
        AND json_extract(payload,'$.scope')=? AND json_extract(payload,'$.occurs')=?
        ORDER BY known DESC, received DESC, id DESC LIMIT 1""",
        (result["venue"],result["symbol"],release,release,result["period"],
         result["currency"],result["scope"],result["occurs"]))
    if not row:
        return None
    expected=json.loads(row["payload"])["values"]["eps"]
    return dict(estimate=expected,delta=round(result["values"]["eps"]-expected,6),
                consensus_id=row["id"],received=row["received"])


def announcements(items):
    # Group visible copies only. Keep distinct numbers and event times separate.
    seen={}
    for item in items:
        if item["kind"]!="NEWS" or not item.get("title"):
            yield item
            continue
        key=(item["symbol"],item["title"].strip().lower(),(item["known"]+19800000)//86400000,
             item.get("occurs"),canonical(item.get("values")))
        if key not in seen:
            seen[key]=item
            item["copies"]=[]
            yield item
        else:
            seen[key]["copies"].append({k:item.get(k) for k in ("id","source","known","received")})


def matched(data,sample,move,cache):
    venue=data["venue"]
    benchmark="NIFTY50" if venue=="NSE" else "SENSEX"
    at=sample[5][0]
    # Freeze sector assignments at the start of each reaction window.
    firms={f["symbol"]:f for f in latest_facts(venue,"FINANCIAL",at)}
    target=firms.get(data["symbol"],{})
    peers=sorted(s for s,f in firms.items() if target.get("sector") and f["sector"]==target["sector"]
                 and s not in (data["symbol"],benchmark))
    result=dict(start=at,end=at+300000,benchmark=benchmark,benchmark_excess_pp=None,
                sector=target.get("sector"),classification=target.get("id"),sector_excess_pp=None,
                available=len(peers),sample=0,standard_error_pp=None,matched=[])
    moves=[]
    for symbol in [benchmark,*peers[:50]]:
        basis="INDEX" if symbol==benchmark else "TRADE"
        if symbol not in cache:
            row=db.one("""SELECT id FROM market_hours h WHERE venue=? AND symbol=? AND day=?
                AND basis=? AND missing=0 AND (basis='INDEX' OR provider=?)
                AND NOT EXISTS (SELECT 1 FROM cash_revision r WHERE r.id=h.id AND blocked=1)
                ORDER BY rowid DESC LIMIT 1""",(venue,symbol,data["day"],basis,data["provider"]))
            cache[symbol]=(row["id"],{b[0]:b for b in history.read(row["id"])["bars"]}) if row else None
        if not cache[symbol]:
            continue
        key,bars=cache[symbol]
        if not all(b[0] in bars for b in sample):
            continue
        initial=bars[at-60000][4]
        change=ratio(bars[at+240000][4]-initial,initial,100)
        if change is None:
            continue
        result["matched"].append(dict(symbol=symbol,id=key,move_pct=change,
                                      classification=firms.get(symbol,{}).get("id")))
        if symbol==benchmark:
            result["benchmark_excess_pp"]=round(move-change,3)
        else:
            moves.append(change)
    if moves:
        result.update(sample=len(moves),sector_excess_pp=round(move-mean(moves),3))
    if len(moves)>1:
        result["standard_error_pp"]=round(stdev(moves)/math.sqrt(len(moves)),3)
    return result


def events(key, index, *, clock="RECEIVED"):
    data = history.read(key)
    check(0<=index<len(data["bars"]), "Invalid decision point")
    bars = data["bars"][:index+1]
    cutoff = bars[-1][0]+60000
    inputs = list(announcements(facts(data["venue"],cutoff,symbol=data["symbol"],clock=clock)))[:100]
    cache={}
    windows={}
    for item in inputs:
        if item["kind"]=="EARNINGS" and clock=="RECEIVED":
            item["surprise"]=surprise(item)
        if item["kind"]=="FINANCIAL":
            item["metrics"]=fundamentals(item["values"])
        at = timestamp(item["occurs"]) if item.get("occurs") else item["known"]
        item["scheduled"]=at>cutoff
        if item["kind"] not in ("NEWS","EVENT","EARNINGS","MACRO") or at>cutoff:
            continue
        first = next((i for i,b in enumerate(bars) if b[0]>=max(item["known"],at,item["received"] if clock=="RECEIVED" else 0)),None)
        if first is None or first<5 or first+5>len(bars):
            continue
        sample = bars[first-5:first+5]
        if sample[-1][0]-sample[0][0]!=540000:
            continue
        item.update(move_pct=ratio(sample[-1][4]-sample[4][4],sample[4][4],100),
                    volume_ratio=ratio(sum(b[5] for b in sample[5:]),sum(b[5] for b in sample[:5])))
        if data["basis"]=="TRADE" and data["venue"] in ("NSE","BSE") and item["move_pct"] is not None:
            if first not in windows:
                windows[first]=matched(data,sample,item["move_pct"],cache)
            item["window"]=windows[first]
    return dict(at=cutoff,items=inputs,clock=clock,retrospective=clock=="PUBLISHED")
