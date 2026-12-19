"""Point-in-time company research. No quote fetching, order submission or broker writes."""
import json
import math
import re
import sqlite3
from collections import defaultdict
from calendar import monthrange
from datetime import date, datetime, UTC
from statistics import median
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field, FiniteFloat, model_validator

from .. import db, event_store
from . import company_history as ledger, intelligence, providers, daily_store
from .chart_research import daily_record
from .contracts import Input, IST, canonical, check, digest, timestamp, valid_symbol
from .filing_import import FilingFile, normalize, parse, UNITS

router=APIRouter()
Venue=Literal["NSE","BSE"]
Scope=Literal["CONSOLIDATED","STANDALONE"]
PREFIX="EQUITY_RESEARCH_V1/"
METRIC=r"^[a-z][a-z0-9_]{0,45}$"


def write(conn, kind, payload, now):
    key=digest([kind,payload])
    conn.execute("INSERT OR IGNORE INTO desk_report VALUES(?,?,?,?)",(key,kind,now,canonical(payload)))
    return key


def policy(conn, name, default=None):
    row=conn.execute("SELECT payload FROM desk_policy WHERE key=?",(PREFIX+name,)).fetchone()
    return json.loads(row[0]) if row else default


def put(conn,name,value):
    conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",(PREFIX+name,canonical(value)))


def stored(kind,at,*,symbol=None,venue=None):
    sql="SELECT id,payload,created FROM desk_report WHERE kind=? AND created<=?"
    args=[kind,at]
    with db.transaction() as conn:
        # Keep reads on the indexed report kind. SQLite-only expressions on a
        # migrated store otherwise project the entire report archive per stock.
        sqlite=isinstance(conn,sqlite3.Connection)
        seq="rowid" if sqlite else "_tf_rowid"
        for field,value in (("symbol",symbol),("venue",venue)):
            if value:
                sql+=f" AND json_extract(payload,'$.request.{field}')=?" if sqlite else " AND position(? in payload)>0"
                args.append(value if sqlite else canonical({field:value})[1:-1])
        rows=conn.execute(sql+f" ORDER BY created DESC,{seq} DESC LIMIT 512",tuple(args)).fetchall()
    for row in rows:
        payload=json.loads(row["payload"])
        check(digest([kind,payload])==row["id"],"Statement integrity error",409)
        if symbol and payload["request"]["symbol"]!=symbol or venue and payload["request"]["venue"]!=venue:
            continue
        yield payload,row["id"],row["created"]


def listing(venue,symbol,at):
    day=datetime.fromtimestamp(at/1000,IST).date().isoformat()
    for link,_,_ in stored(ledger.LINK+venue+"/"+symbol,at):
        data=ledger.history(link["issuer_id"],day,at,None)["records"]
        active=[r for r in data if r["active"]]
        identity=next((r for r in active if r["kind"]=="LISTING" and r["venue"]==venue and r["symbol"]==symbol),None)
        if identity:
            return identity["isin"],active
    return None,[]


@router.post("/fundamentals/import")
def upload(req:FilingFile):
    now=providers.now()
    values,unknown=parse(req,now)
    isin,_=listing(req.venue,req.symbol,now)
    check(not isin or isin==req.isin,"Conflict with dated listing. Review company history.",409)
    kind=PREFIX+"filing/"+req.venue+"/"+req.symbol
    record=dict(req.model_dump(exclude={"confirm","replaces"}),values=values)
    head=kind+"/"+req.period+"/"+req.frequency+"/"+req.scope
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        seq="rowid" if isinstance(conn,sqlite3.Connection) else "_tf_rowid"
        latest=conn.execute(f"SELECT payload FROM desk_report WHERE kind=? ORDER BY created DESC,{seq} DESC LIMIT 1",(kind,)).fetchone()
        if latest and not isin:
            check(json.loads(latest[0])["isin"]==req.isin,"Review stock identity in company history before changing the ISIN",409)
        prior=policy(conn,head)
        before=json.loads(conn.execute("SELECT payload FROM desk_report WHERE id=?",(prior,)).fetchone()[0]) if prior else None
        if before and {k:v for k,v in before.items() if k!="replaces"}==record:
            return dict(id=prior,added=0,values=values,ignored=unknown,confirm=prior,previous=prior,duplicate=True)
        record["replaces"]=prior
        match=digest([kind,record])
        if not req.confirm:
            return dict(values=values,ignored=unknown,confirm=match,previous=prior,duplicate=prior==match)
        check(req.confirm==match,"The filing changed after preview",409)
        check(req.replaces==prior,"Review the previous filing before replacing it",409)
        if prior:
            check(before["isin"]==req.isin and timestamp(before["published"])<=timestamp(req.published),
                  "Review issuer or publication chronology",409)
        key=write(conn,kind,record,now)
        put(conn,head,key)
        event_store.emit(conn,key=digest(["research-filing",key]),stage="FILING_REVISED" if prior else "FILING_AVAILABLE",
                         severity="INFO",mode="RESEARCH",at_ms=now,venue=req.venue,symbol=req.symbol)
    return dict(id=key,added=1)


def derived(row,prior=None):
    v=dict(row)
    def ratio(key,a,b,factor=1):
        if a is not None and b is not None and b>0:
            value=a*factor/b
            if math.isfinite(value):
                v[key]=round(value,5)
    def sub(key,a,b):
        if a in v and b in v:
            v[key]=v[a]-v[b]
    if "fcf" not in v and "operating_cash_flow" in v and "capex" in v:
        v["fcf"]=v["operating_cash_flow"]-abs(v["capex"])
    if "market_cap" not in v and "shares" in v and "price" in v:
        v["market_cap"]=v["price"]*v["shares"]
    sub("net_borrowing","debt","cash")
    if "ev" not in v and "market_cap" in v and "net_borrowing" in v:
        v["ev"]=v["market_cap"]+v["net_borrowing"]
    for key,a,b,scale in [
        ("net_margin","net_income","revenue",100),("operating_margin","operating_profit","revenue",100),
        ("debt_equity","debt","equity",1),("cash_conversion","operating_cash_flow","net_income",100),
        ("interest_cover","operating_profit","interest",1),("net_debt","net_borrowing","ebitda",1),
        ("fcf_yield","fcf","market_cap",100),("ev_ebitda","ev","ebitda",1),
        ("pe","price","eps",1),("pb","market_cap","equity",1),("earnings_yield","net_income","market_cap",100),
        ("dividend_yield","dividend_per_share","price",100),("current_ratio","current_assets","current_liabilities",1),
        ("gross_margin","gross_profit","revenue",100)]:
        ratio(key,v.get(a),v.get(b),scale)
    if prior:
        for name in ("revenue","net_income","operating_profit","eps","fcf","shares"):
            if name in v and prior.get(name,0)>0:
                ratio(name+"_yoy",v[name]-prior[name],prior[name],100)
        for name,a,b,k in [("roe","net_income","equity",100),("asset_turnover","revenue","assets",1),
                            ("receivable_days","receivables","revenue",365),("inventory_days","inventory","cost_of_goods",365),
                            ("payable_days","payables","cost_of_goods",365)]:
            if name.endswith("_days"):
                if a in v and a in prior:
                    ratio(name,(v[a]+prior[a])/2,v.get(b),k)
            elif b in v and b in prior:
                ratio(name,v.get(a),(v[b]+prior[b])/2,k)
        if all(k in r for k in ("assets","current_liabilities") for r in (v,prior)):
            ratio("roce",v.get("operating_profit"),sum(r["assets"]-r["current_liabilities"] for r in (v,prior))/2,100)
    return v


def prices(venue,symbol,at):
    row=daily_record(venue,symbol,datetime.fromtimestamp(at/1000,UTC).isoformat(timespec="milliseconds").replace("+00:00","Z"))
    if not row:
        return {}
    d=daily_store.unpack(row)["data"]
    day=datetime.fromtimestamp(at/1000,IST).date().isoformat()
    bars=[b for b in d["bars"] if b["date"]<=day]
    if not bars:
        return {}
    close=bars[-1]["close"]
    out={"price":close}
    if len(bars)>1:
        out["change"]=(close/bars[-2]["close"]-1)*100
    from ..indicators import average, rsi, Bar
    for n in (20,50,200):
        if len(bars)>=n:
            ema=average([b["close"] for b in bars],n,"EMA")[-1]
            out[f"above_ema{n}"]=(close/ema-1)*100
    if len(bars)>14:
        value=next(iter(rsi([Bar(time=i,**{k:b[k] for k in ("open","high","low","close")}) for i,b in enumerate(bars)],14).values()))[-1]
        if value is not None:
            out["rsi"]=value
    return dict(values=out,day=bars[-1]["date"],basis=d["basis"],id=row["id"])

def research(venue,symbol,at,scope,frequency):
    check(valid_symbol(venue,symbol),"Invalid stock")
    isin,records=listing(venue,symbol,at)
    sector=next((r["sector"] for r in records if r["kind"]=="SECTOR"),"")
    groups={}
    warnings=set()
    filings=[]
    def accept(period,freq,values,source,key,received,origin,published=None):
        if not period or not values:
            return
        try:
            if re.fullmatch(r"\d{4}-\d{2}",period):
                year,month=map(int,period.split("-"))
                end=date(year,month,monthrange(year,month)[1])
            else:
                end=date.fromisoformat(period)
                if end.isoformat()!=period:
                    raise ValueError
            cutoff=min(at,received,timestamp(published) if published else received)
            if end>datetime.fromtimestamp(cutoff/1000,IST).date():
                raise ValueError
        except (ValueError,HTTPException):
            warnings.add("Excluded a report with an invalid or future reporting period.")
            return
        name=(period[:7],freq)
        doc=dict(period=period,frequency=freq,scope=scope,values=values,source=source,id=key,
                 received=received,origin=origin,published=published)
        filings.append(doc)
        groups.setdefault(name,doc)
    for item in records:
        if item["kind"]=="FILING" and item["scope"]==scope:
            accept(item["period"],item["frequency"],{k:v/100 for k,v in item["values"].items() if v is not None},
                   item["source"],item["id"],item["received_ms"],"Issuer ledger",item["published"])
    for doc,key,received in stored(PREFIX+"filing/"+venue+"/"+symbol,at):
        if isin and isin!=doc["isin"]:
            warnings.add("Listing identity conflict. Check ISIN.")
            continue
        isin=doc["isin"]
        sector=sector or doc["sector"]
        if doc["scope"]==scope:
            accept(doc["period"],doc["frequency"],doc["values"],doc["source"],key,received,"Imported filing",doc["published"])
    facts=intelligence.facts(venue,at,symbol=symbol,limit=500)
    events=[dict(id=r["id"],symbol=r["symbol"],received=r["received"],title=r["title"],kind=r["kind"],source=r["source"],published=r["published"],
                 occurs=r.get("occurs")) for r in facts if r["kind"]!="FINANCIAL"]
    for item in records:
        if item["kind"]=="ACTION":
            events.append(dict(id=item["id"],symbol=symbol,received=item["received_ms"],title=item["action"],kind="ACTION",source=item["source"],
                               published=item["published"],occurs=item["ex_date"]))
    ownership=[]
    competitors=[]
    profile={}
    for doc,key,received in stored("COMPANY",at,symbol=symbol,venue=venue):
        req=doc["request"]
        if isin and req["isin"]!=isin:
            warnings.add("Excluded a provider response for a different ISIN")
            continue
        isin=req["isin"]
        evidence=doc["evidence"]
        peers=evidence.get("peers",{}).get("data")
        if not competitors and isinstance(peers,list):
            for peer in peers[:30]:
                if isinstance(peer,dict) and isinstance(peer.get("instrument_key"),str):
                    competitors.append({k:v for k,v in peer.items() if isinstance(v,str) and k in
                                        ("instrument_key","company_profile","sector")})
        if not profile and isinstance(evidence.get("profile",{}).get("data"),dict):
            info=evidence["profile"]["data"]
            profile={k:v for k,v in info.items() if isinstance(v,str) and k in ("company_name","business_description","company_profile","sector","industry","name")}
            sector=sector or profile.get("sector","")
        if not ownership and "owners" in evidence:
            raw=evidence["owners"]["data"]
            for group in raw if isinstance(raw,list) else []:
                if isinstance(group,dict) and isinstance(group.get("history"),list):
                    points=[p for p in group["history"] if isinstance(p,dict) and isinstance(p.get("period"),str)
                            and isinstance(p.get("value"),(float,int)) and 0<=p["value"]<=100]
                    if points and isinstance(group.get("category"),str):
                        ownership.append(dict(category=group["category"],history=points[:40],received=received))
        merged=defaultdict(dict)
        for resource in ("annual","quarterly","cash","balance"):
            e=evidence.get(resource)
            if not e or e["params"].get("type","").upper()!=scope:
                continue
            unit=e.get("units_in","").strip().lower()
            if unit not in UNITS:
                warnings.add("Refresh older Upstox statements to verify units.")
                continue
            for month,values in e["data"].items():
                for label,value in values.items():
                    try:
                        result=normalize(label,value,unit)
                    except (ArithmeticError, ValueError):
                        warnings.add("An invalid provider value was skipped.")
                        continue
                    if result:
                        merged[(month,"QUARTERLY" if resource=="quarterly" else "ANNUAL")][result[0]]=result[1]
        for (period,freq),values in merged.items():
            accept(period,freq,values,"https://upstox.com/",key,received,"Upstox")
    if venue=="NSE":
        for doc,key,received in stored("ANNUAL",at,symbol=symbol):
            sector=sector or doc["facts"].get("sector","")
            for report in doc["annual"]:
                if report.get("scope")==scope:
                    accept(report["period"],"ANNUAL",{k:v for k,v in report["values"].items() if v is not None},
                           doc["facts"]["source"],key,received,"FMP")
    for fact in facts:
        if fact["kind"]=="FINANCIAL" and fact["symbol"]==symbol and fact.get("scope")==scope and fact.get("currency")=="INR":
            sector=sector or fact.get("sector","")
            accept(fact["period"],fact["frequency"],fact["values"],fact["source"],fact["id"],fact["received"],"Saved evidence",fact["published"])
    quote=prices(venue,symbol,at)
    history=sorted((d for d in groups.values() if d["frequency"]==frequency),key=lambda r:r["period"],reverse=True)
    # Prior periods need the same derived inputs as the current period, including free cash flow.
    comparable={d["period"][:7]:derived(d["values"]) for d in history}
    for index,doc in enumerate(history):
        period=doc["period"]
        def prior(n):
            return comparable.get(str(int(period[:4])-n)+period[4:7],{})
        last=prior(1)
        values=derived(doc["values"],last)
        if frequency=="QUARTERLY":
            for field in ("pe","ev_ebitda","earnings_yield","roe","roce","inventory_days","receivable_days","payable_days","asset_turnover"):
                values.pop(field,None)
            if index+1<len(history):
                a=history[index+1]
                if re.match(r"^\d{4}-\d{2}",a["period"]) and (datetime.strptime(period[:7],"%Y-%m")-datetime.strptime(a["period"][:7],"%Y-%m")).days in range(80,101):
                    for k in ("revenue","net_income","eps"):
                        if k in values and a["values"].get(k,0)>0:
                            values[k+"_qoq"]=100*(values[k]/a["values"][k]-1)
        else:
            for n in (3,5,10):
                for k in ("revenue","net_income","eps","fcf"):
                    if prior(n).get(k,0)>0 and values.get(k,0)>0:
                        values[f"{k}_cagr{n}"]=round(((values[k]/prior(n)[k])**(1/n)-1)*100,4)
        doc["metrics"]=values
    ttm={}
    quarters=sorted([d for d in groups.values() if d["frequency"]=="QUARTERLY" and re.match(r"^\d{4}-\d{2}",d["period"])],key=lambda d:d["period"][:7],reverse=True)[:4]
    dates=[datetime.strptime(d["period"][:7],"%Y-%m") for d in quarters]
    if len(dates)==4 and all(80<=(x-y).days<=100 for x,y in zip(dates,dates[1:])):
        ttm={k:sum(q["values"][k] for q in quarters) for k in ("revenue","net_income","eps","operating_profit","ebitda")
             if all(k in q["values"] for q in quarters)}
    metrics=dict(history[0]["metrics"] if history else {})
    metrics.update(quote.get("values",{}))
    delivery=next((r["values"] for r in facts if r["kind"]=="DELIVERY" and r["symbol"]==symbol),None)
    if delivery and delivery["traded"]>0:
        metrics["delivery"]=100*delivery["delivered"]/delivery["traded"]
    if history and quote.get("basis")=="CLOSE" and quote["day"]>=history[0]["period"]:
        current=derived(metrics)
        for name in ("market_cap","pb","ev","pe","earnings_yield","fcf_yield","dividend_yield","ev_ebitda"):
            if name in current and (frequency=="ANNUAL" or name in ("market_cap","pb","ev")):
                metrics[name]=current[name]
    for item in ownership:
        field={"promoters":"promoter_pct","fii":"fii_pct","public":"public_pct"}.get(item["category"])
        if field and item["history"] and isinstance(item["history"][0].get("value"),(int,float)):
            metrics.setdefault(field,item["history"][0]["value"])
    if ttm.get("eps",0)>0 and quote.get("basis")=="CLOSE" and quote["day"]>=quarters[0]["period"]:
        metrics["pe_ttm"]=metrics["price"]/ttm["eps"]
        if metrics.get("eps_cagr3",0)>0:
            metrics["peg"]=metrics["pe_ttm"]/metrics["eps_cagr3"]
    return dict(symbol=symbol,venue=venue,isin=isin,sector=sector,profile=profile,scope=scope,frequency=frequency,
                at=at,period=history[0]["period"] if history else None,history=history,metrics=metrics,ttm=ttm,
                quote=quote,events=events,filings=filings,ownership=ownership,competitors=competitors,
                warnings=sorted(warnings),order_authority=False)


@router.get("/fundamentals/company")
@router.get("/fundamentals/statements")
@router.get("/fundamentals/ratios")
def company(venue:Venue,symbol:str,scope:Scope="CONSOLIDATED",frequency:Literal["ANNUAL","QUARTERLY"]="ANNUAL",
            at:int|None=None):
    now=providers.now()
    check(at is None or 0<=at<=now,"Choose an available research cutoff")
    return research(venue,symbol,now if at is None else at,scope,frequency)

class Rule(Input):
    metric:str=Field(pattern=METRIC)
    low:FiniteFloat
    high:FiniteFloat
    weight:int=Field(ge=1,le=100)
    @model_validator(mode="after")
    def limits(self):
        if self.low==self.high or max(abs(self.high),abs(self.low))>1e20:
            raise ValueError("Choose distinct endpoints")
        return self


class Filter(Input):
    metric:str=Field(pattern=METRIC)
    op:Literal[">","<","=",">=","<="]
    value:FiniteFloat


class Selection(Input):
    venue:Venue
    symbols:list[str]=Field(min_length=1,max_length=12)
    scope:Scope="CONSOLIDATED"
    frequency:Literal["ANNUAL","QUARTERLY"]="ANNUAL"
    rules:list[Rule]=Field(default_factory=list,max_length=24)
    groups:list[list[Filter]]=Field(default_factory=list,max_length=8)

    @model_validator(mode="after")
    def valid(self):
        if self.rules and sum(r.weight for r in self.rules)!=100:
            raise ValueError("Weights must total 100")
        if any(not valid_symbol(self.venue,s) for s in self.symbols) or len(set(self.symbols))!=len(self.symbols):
            raise ValueError("Use distinct exchange symbols")
        if any(not 1<=len(g)<=12 for g in self.groups):
            raise ValueError("Each group needs 1 to 12 rules")
        return self


def score(values,rules):
    weight=points=0
    parts=[]
    for r in rules:
        v=values.get(r.metric)
        contribution=None
        if v is not None:
            weight+=r.weight
            contribution=r.weight*min(1,max(0,(v-r.low)/(r.high-r.low)))
            points+=contribution
        parts.append(dict(metric=r.metric,value=v,points=contribution,weight=r.weight))
    return dict(score=round(100*points/weight,2) if weight>=80 else None,coverage=weight,parts=parts)


def matches(values,groups):
    def test(r):
        v=values.get(r.metric)
        if v is None:
            return None
        return {">":v>r.value,"<":v<r.value,"=":v==r.value,">=":v>=r.value,"<=":v<=r.value}[r.op]
    if not groups:
        return True
    partial=False
    for g in groups:
        flags=[test(r) for r in g]
        if all(flags):
            return True
        if False not in flags:
            partial=True
    return None if partial else False


@router.post("/fundamentals/peers")
@router.post("/fundamentals/screen")
def screen(req:Selection):
    return screen_at(req,providers.now())


def screen_at(req,at):
    rows=[]
    for symbol in req.symbols:
        data=research(req.venue,symbol,at,req.scope,req.frequency)
        metrics=data["metrics"]
        grade=score(metrics,req.rules)
        latest=data["history"][0] if data["history"] else None
        identity=latest["id"] if latest else None
        # Provider receipts also contain unrelated news, quotes and request times.
        # Only a change to the statement itself should notify a filing subscriber.
        filing=identity
        if latest and latest["origin"] in ("Upstox","FMP"):
            filing=digest([data["isin"],req.scope,req.frequency,latest["period"],latest["values"]])
        # Market-wide events belong on the timeline, not in each issuer's alerts.
        # Compare both feeds by receipt time so a fact cannot mask a newer ledger action.
        actions=(e for e in data["events"] if e["symbol"]==symbol and e["kind"] in
                 ("DIVIDEND","SPLIT","RIGHTS","EVENT","EARNINGS","ACTION"))
        action=max(actions,key=lambda e:(e["received"],e["id"]),default=None)
        rows.append(dict(symbol=symbol,isin=data["isin"],sector=data["sector"],period=data["period"],
                         action=action["id"] if action else None,
                         price_day=data["quote"].get("day"),revision=identity,filing=filing,metrics=metrics,**grade,
                         matches=matches(dict(metrics,score=grade["score"]),req.groups)))
    for row in rows:
        peers=[p for p in rows if row["period"] and row["sector"] and p["period"]==row["period"]
               and p["sector"]==row["sector"] and (p["isin"] or p["symbol"])!=(row["isin"] or row["symbol"])]
        row["peers"]=len(peers)
        row["medians"]={k:median(p["metrics"][k] for p in peers if k in p["metrics"])
                        for k in row["metrics"] if any(k in p["metrics"] for p in peers)}
    return dict(rows=rows,at=at,order_authority=False)


class Saved(Selection):
    kind:Literal["watchlist","score","screen","alert"]
    name:str=Field(min_length=1,max_length=64)
    enabled:bool=True
    revision:int=Field(ge=0)
    columns:list[str]=Field(default_factory=list,max_length=30)
    trigger:Literal["cross","filing","action"]="cross"

    @model_validator(mode="after")
    def validate_columns(self):
        if len(set(self.columns))!=len(self.columns) or any(not re.fullmatch(METRIC,c) for c in self.columns):
            raise ValueError("Use distinct metric names for exported columns")
        return self


@router.get("/watchlists")
def saved(venue:Venue):
    with db.transaction() as conn:
        return policy(conn,"lists/"+venue,[])


def alert_reading(row,trigger,at):
    field={"cross":"matches","filing":"filing","action":"action"}[trigger]
    return dict(value=row[field],period=row["period"],at=at)


@router.post("/fundamentals/scores")
@router.post("/watchlists/alerts")
@router.post("/watchlists")
def save(req:Saved):
    check(req.kind!="alert" or req.groups or req.trigger!="cross","Choose a crossing condition")
    key="lists/"+req.venue
    # Capture the baseline at save/resume, before the next scheduled poll.
    # Read evidence outside the write transaction, then bind it to this revision.
    baseline=screen(req) if req.kind=="alert" and req.enabled else None
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        entries=policy(conn,key,[])
        prev=next((item for item in entries if item["kind"]==req.kind and item["name"]==req.name),None)
        check(req.revision==(prev["revision"] if prev else 0),"Reopen the latest revision",409)
        item=req.model_dump()|{"revision":req.revision+1}
        item["id"]=write(conn,PREFIX+req.kind,item,providers.now())
        if baseline:
            for row in baseline["rows"]:
                reading=alert_reading(row,req.trigger,baseline["at"])
                if req.trigger!="cross" or reading["value"] is not None:
                    put(conn,"state/"+item["id"]+"/"+row["symbol"],reading)
        put(conn,key,[other for other in entries if other!=prev]+[item])
    return item


def legacy_baselines(req,prefix):
    """Reconstruct pre-upgrade readings at their original cutoff, outside the writer lock."""
    if req.trigger=="cross":
        return {}
    with db.transaction() as conn:
        states={s:policy(conn,prefix+s) for s in req.symbols}
    upgrades={}
    for symbol,state in states.items():
        if state and "period" not in state:
            prior=screen_at(req.model_copy(update={"symbols":[symbol]}),state["at"])["rows"][0]
            upgrades[symbol]=(state,alert_reading(prior,req.trigger,state["at"]))
    return upgrades


def evaluate_alerts():
    for venue in ("NSE","BSE"):
        for item in saved(venue):
            if item["kind"]!="alert" or not item["enabled"]:
                continue
            req=Saved.model_validate({k:v for k,v in item.items() if k!="id"})
            prefix="state/"+item["id"]+"/"
            upgrades=legacy_baselines(req,prefix)
            batch=screen(req)
            with db.transaction() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if item not in policy(conn,"lists/"+venue,[]):
                    continue
                for row in batch["rows"]:
                    symbol=row["symbol"]
                    key=prefix+symbol
                    reading=alert_reading(row,req.trigger,batch["at"])
                    current=reading["value"]
                    previous=policy(conn,key)
                    if previous and previous["at"]>batch["at"]:
                        continue
                    if symbol in upgrades and previous==upgrades[symbol][0]:
                        previous=upgrades[symbol][1]
                        put(conn,key,previous)
                    if current is None and (previous or req.trigger=="cross"):
                        continue
                    if previous and previous["value"]==current:
                        continue
                    put(conn,key,reading)
                    if previous:
                        revised=previous["value"] and previous.get("period")==row["period"]
                        stage=("SCREEN_ENTERED" if current else "SCREEN_EXITED") if req.trigger=="cross" else (
                               ("FILING_REVISED" if revised else "FILING_AVAILABLE")
                               if req.trigger=="filing" else "CORPORATE_ACTION")
                        evidence=write(conn,PREFIX+"crossing",dict(alert=item["id"],row=row,previous=previous,
                                      current=current,at=batch["at"]),batch["at"])
                        event_store.emit(conn,key=evidence,stage=stage,mode="RESEARCH",severity="INFO",
                                         at_ms=batch["at"],venue=venue,symbol=symbol,reason="WATCHLIST_ALERT")


def eligible_at(key,venue,symbol,opening):
    row=db.one("SELECT payload FROM desk_report WHERE id=? AND kind=?",(key,PREFIX+"screen"))
    check(row,"Saved stock screen unavailable",409)
    payload=json.loads(row["payload"])
    check(digest([PREFIX+"screen",payload])==key and payload["venue"]==venue,
          "Stock screen belongs to a different venue or revision",409)
    req=Saved.model_validate(payload)
    if not req.groups:
        return None
    # Evaluate immutable rules against what had been received at the session open.
    # Never use current watchlist membership to reconstruct the historical universe.
    values=research(venue,symbol,opening,req.scope,req.frequency)["metrics"]
    return matches(dict(values,score=score(values,req.rules)["score"]),req.groups)
