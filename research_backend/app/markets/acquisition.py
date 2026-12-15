"""Explicit opt-in downloads. Persist bounded pages, never credentials."""
import asyncio
import json
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field, model_validator

from .. import db
from . import imports, sources, providers, financials, tape
from .contracts import Input, canonical, check, digest

router=APIRouter()


class Listing(sources.Stock):
    start: date = Field(strict=False)
    end: date | None = Field(default=None,strict=False)
    source: str = Field(pattern=r"^https://[^ @]+$",max_length=512)
    provider_id: str | None = Field(default=None,max_length=64)

    @model_validator(mode="before")
    @classmethod
    def iso(cls,data):
        if isinstance(data,dict):
            for k in ("start","end"):
                v=data.get(k)
                if v is not None and (not isinstance(v,str) or date.fromisoformat(v).isoformat()!=v):
                    raise ValueError("Use ISO calendar dates")
        return data


class Register(Input):
    listings: list[Listing] = Field(min_length=1,max_length=10000)

    @model_validator(mode="after")
    def unique(self):
        for attr in ("symbol","isin","provider_id"):
            until={}
            for row in sorted(self.listings,key=lambda x:x.start):
                if row.venue=="FX" or row.end and row.end<=row.start:
                    raise ValueError("Use nonempty Indian trading date intervals")
                if not getattr(row,attr):
                    continue
                key=(row.venue,getattr(row,attr))
                if key in until and row.start<until[key]:
                    raise ValueError("Overlapping "+attr+" identity")
                until[key]=row.end or date.max
        return self


@router.post("/archive/register")
def register(req:Register):
    return tape.report("LISTINGS",req.model_dump(mode="json"))


def active(key,venue,first,last):
    data=tape.saved(key)
    check("listings" in data,"Choose a dated listing register",409)
    return {r["symbol"]:r for r in data["listings"] if r["venue"]==venue and r["start"]<=first
            and (not r["end"] or last<r["end"])}


class Request(Input):
    registry_id: str | None = Field(default=None,pattern="^[a-f0-9]{64}$")
    kind: Literal["FX","INDIA","ISSUERS"]
    start: str
    end: str
    fx: imports.FXRange | None = None
    assets: list[sources.Stock] = Field(default_factory=list,max_length=500)
    membership: bool = False
    annual: bool = False
    recover: bool = False


@router.post("/archive/queue")
def enqueue(req:Request):
    start,end=sources.span(req.start,req.end,3660)
    pages=[]
    pin=None
    if req.registry_id:
        check(req.kind!="FX","Listing evidence requires cash equities")
        if req.kind=="ISSUERS" and not req.assets and req.membership:
            pin=imports.members(req.end)
            rows=active(req.registry_id,"NSE",req.end,req.end)
            missing=sorted(set(pin["symbols"])-rows.keys())
            check(not missing,"Missing dated ISINs for "+str(len(missing))+" symbols including "+", ".join(missing[:5]),409)
            check(0<len(pin["symbols"])<=500,"Review the reconstructed cohort size",409)
            req=req.model_copy(update=dict(assets=[sources.Stock(venue="NSE",symbol=s,isin=rows[s]["isin"])
                                                   for s in pin["symbols"]]))
        else:
            registers={v:active(req.registry_id,v,req.start,req.end) for v in {a.venue for a in req.assets}}
            check(all(registers[a.venue].get(a.symbol,{}).get("isin")==a.isin for a in req.assets),
                  "Missing listing or identity changed during range. Split at each boundary.",409)
    if req.kind=="FX":
        check(req.fx and not req.assets and req.fx.first_hour<=req.fx.last_hour,"Select FX hours")
    else:
        check(req.assets and len({a.key for a in req.assets})==len(req.assets),"Provide distinct issuer ISINs")
        if req.membership:
            pin=pin or imports.members(req.end)
            check(all(a.venue=="NSE" and a.symbol in pin["symbols"] for a in req.assets),
                  "Issuer outside reconstructed membership",409)
    if req.kind=="ISSUERS":
        for a in req.assets:
            pages.append(["company",a.model_dump()])
            if req.annual and a.venue=="NSE":
                pages.append(["annual",dict(venue=a.venue,symbol=a.symbol)])
    else:
        while start<=end:
            last=min(end,start+timedelta(days=26 if req.kind=="INDIA" else 0))
            dates=dict(start=start.isoformat(),end=last.isoformat())
            if req.fx and req.kind=="FX":
                pages.append(["fx",req.fx.model_dump()|dates])
            else:
                pages.extend(["india",dict(**a.model_dump(),**dates,recover=req.recover)] for a in req.assets)
            check(len(pages)<=4000,"Split large universes into smaller batches")
            start=last+timedelta(days=1)
    # Renew an issuer refresh on a later date without re-fetching completed pages in the same batch.
    job=digest([req.model_dump(exclude={"registry_id"} if not req.registry_id else set()),pin and pin["source"]])
    with db.transaction() as conn:
        conn.executemany("INSERT OR IGNORE INTO archive_page(job,page,payload,status) VALUES(?,?,?,'QUEUED')",
                         ((job,i,canonical(page)) for i,page in enumerate(pages)))
    return progress(job)


@router.get("/archive/queue/{job}")
def progress(job:str,after:int=-1):
    counts=db.rows("SELECT status,count(*) n FROM archive_page WHERE job=? GROUP BY status",(job,))
    check(counts,"Unknown download",404)
    rows=db.rows("""SELECT page,status,attempts,receipt,reason FROM archive_page
        WHERE job=? AND page>? ORDER BY page LIMIT 100""",(job,after))
    return dict(job=job,counts=counts,rows=rows,complete=all(r["status"]=="DONE" for r in counts))


@router.post("/archive/queue/{job}/{action}")
def control(job:str,action:Literal["cancel","resume"]):
    with db.transaction() as conn:
        if action=="cancel":
            conn.execute("UPDATE archive_page SET status='CANCELLED' WHERE job=? AND status IN ('QUEUED','RUNNING')",(job,))
        else:
            conn.execute("""UPDATE archive_page SET status='QUEUED',attempts=0,lease=0
                         WHERE job=? AND status IN ('CANCELLED','FAILED','PARTIAL')""",(job,))
    return progress(job)


def claim():
    now=providers.now()
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE archive_page SET status='FAILED',reason='Interrupted' WHERE status='RUNNING' AND lease<=? AND attempts>=3",(now,))
        row=conn.execute("""SELECT * FROM archive_page WHERE status IN ('QUEUED','RUNNING')
            AND lease<=? AND attempts<3 ORDER BY rowid LIMIT 1""",(now,)).fetchone()
        if row:
            lease=now+1800000
            conn.execute("UPDATE archive_page SET status='RUNNING',lease=?,attempts=attempts+1 WHERE job=? AND page=?",
                         (lease,row["job"],row["page"]))
            return dict(dict(row),lease=lease)


async def consume():
    page=await asyncio.to_thread(claim)
    if not page:
        return False
    name,args=json.loads(page["payload"])
    fn,model={"fx":(imports.download_hours,imports.FXRange),"india":(sources.india,sources.HistoryRange),
              "company":(imports.company,sources.Stock),"annual":(financials.update,sources.Instrument)}[name]
    receipt=reason=None
    try:
        report=await fn(model.model_validate(args))
        receipt=report["id"]
        status="DONE" if report.get("complete",True) and not report.get("unavailable") else "PARTIAL"
    except HTTPException as exc:
        status="QUEUED" if exc.status_code in (429,502,503,504) and page["attempts"]<2 else "FAILED"
        reason=f"Provider or validation error {exc.status_code}"
    except (ValueError,KeyError,TypeError):
        status,reason="FAILED","Invalid page or source schema"
    with db.transaction() as conn:
        conn.execute("""UPDATE archive_page SET status=?,lease=?,receipt=?,reason=?
                     WHERE job=? AND page=? AND lease=? AND status='RUNNING'""",
                     (status,providers.now()+60000*(2**page["attempts"]),receipt,reason,
                      page["job"],page["page"],page["lease"]))
    return True
