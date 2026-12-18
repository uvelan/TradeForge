"""Explicit opt-in downloads. Persist bounded pages, never credentials."""
import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field, model_validator

from .. import db
from . import archive_coverage, cohorts, imports, sources, providers, financials, tape
from .contracts import IST, Input, Venue, canonical, check, digest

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
    incremental: bool = False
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
    if req.incremental:
        check(req.kind in ("FX","INDIA") and not req.membership,
              "Daily continuation uses an explicit history list without a fixed membership date")
        check(len(req.assets)<=12,"Daily continuation supports up to 12 instruments")
    pin=None
    if req.registry_id:
        check(req.kind!="FX","Listing evidence requires cash equities")
        check(req.kind!="INDIA" or not req.recover,"Disable current-symbol recovery for a pinned listing",409)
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
                pages.extend(["india",dict(**a.model_dump(),**dates,recover=req.recover,registry_id=req.registry_id)]
                             for a in req.assets)
            check(len(pages)<=4000,"Split large universes into smaller batches")
            start=last+timedelta(days=1)
    # Renew an issuer refresh on a later date without re-fetching completed pages in the same batch.
    omit={field for field in ("registry_id","incremental") if not getattr(req,field)}
    job=digest([req.model_dump(exclude=omit),pin and pin["source"]])
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if req.incremental:
            conn.execute("INSERT OR IGNORE INTO archive_follow VALUES(?,?,?,1,NULL)",
                         (job,end.isoformat(),canonical(req.model_dump())))
        _insert_pages(conn,job,pages)
    return progress(job)


def _insert_pages(conn, job, pages):
    conn.executemany("INSERT OR IGNORE INTO archive_page(job,page,payload,status) VALUES(?,?,?,'QUEUED')",
                     ((job,i,canonical(page)) for i,page in enumerate(pages)))


@router.post("/archive/coverage")
def coverage(req: archive_coverage.Selection):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        report, _ = archive_coverage.build(conn, req)
    return report


@router.post("/archive/coverage/queue")
def enqueue_gaps(req: archive_coverage.Confirmation):
    check(req.confirm, "Confirm your permission to download the selected provider history")
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        report, pages = archive_coverage.build(conn, req.selection)
        check(req.preview == report["preview"], "Coverage changed. Preview gaps again.", 409)
        check(pages, "No eligible gaps to download", 409)
        if req.selection.kind == "INDIA":
            sources.token()
        job = digest(["coverage-v1", pages])
        _insert_pages(conn, job, pages)
    return progress(job)


@router.get("/archive/queue/{job}")
def progress(job:str,after:int=-1):
    counts=db.rows("SELECT status,count(*) n FROM archive_page WHERE job=? GROUP BY status",(job,))
    check(counts,"Unknown download",404)
    rows=db.rows("""SELECT page,status,attempts,receipt,reason FROM archive_page
        WHERE job=? AND page>? ORDER BY page LIMIT 100""",(job,after))
    follow=db.one("SELECT enabled,through,reason FROM archive_follow WHERE job=?",(job,))
    cohort=db.one("SELECT selection FROM archive_cohort WHERE job=?", (job,))
    return dict(job=job,counts=counts,rows=rows,follow=follow,complete=all(r["status"]=="DONE" for r in counts),
                **({"selection": json.loads(cohort["selection"])} if cohort else {}))


@router.post("/archive/queue/{job}/{action}")
def control(job:str,action:Literal["cancel","resume"],venue:Venue | None = None):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if venue is not None:
            # An older batch may span exchanges. Check all pages under the writer
            # lock before changing either the continuation or any page status.
            mismatch = conn.execute("""SELECT 1 FROM archive_page WHERE job=? AND
                CASE json_extract(payload,'$[0]')
                    WHEN 'fx' THEN 'FX'
                    ELSE json_extract(payload,'$[1].venue')
                END IS NOT ? LIMIT 1""", (job, venue)).fetchone()
            check(not mismatch, "This download includes another venue. Check the job ID.", 409)
        conn.execute("UPDATE archive_follow SET enabled=?,reason=NULL WHERE job=?",(int(action=="resume"),job))
        if action=="cancel":
            conn.execute("UPDATE archive_page SET status='CANCELLED' WHERE job=? AND status IN ('QUEUED','RUNNING')",(job,))
        else:
            conn.execute("""UPDATE archive_page SET status='QUEUED',attempts=0,lease=0
                         WHERE job=? AND status IN ('CANCELLED','FAILED','PARTIAL')""",(job,))
    return progress(job)


def advance(conn,now):
    # The caller holds the same writer lock as cancel/resume. Append at most one
    # completed date, including after a restart. Failed pages retain their gaps.
    for row in conn.execute("""SELECT * FROM archive_follow f WHERE enabled=1
            AND NOT EXISTS (SELECT 1 FROM archive_page a WHERE a.job=f.job AND a.status IN ('QUEUED','RUNNING'))
            ORDER BY through,job"""):
        job=row["job"]
        try:
            req=Request.model_validate_json(row["request"])
            day=date.fromisoformat(row["through"])+timedelta(days=1)
            if day>=datetime.fromtimestamp(now/1000,UTC if req.kind=="FX" else IST).date():
                continue
            label=day.isoformat()
            dates=dict(start=label,end=label)
            if req.kind=="FX" and req.fx:
                pages=[["fx",req.fx.model_dump()|dates]]
            else:
                check(req.kind=="INDIA" and req.assets,"Invalid follow-up request",409)
                if req.registry_id:
                    mappings={v:active(req.registry_id,v,label,label) for v in {a.venue for a in req.assets}}
                    check(all(mappings[a.venue].get(a.symbol,{}).get("isin")==a.isin for a in req.assets),
                          "Listing coverage ended. Review the register before continuing.",409)
                pages=[["india",dict(**a.model_dump(),**dates,registry_id=req.registry_id,recover=req.recover)]
                       for a in req.assets]
            offset=conn.execute("SELECT max(page)+1 FROM archive_page WHERE job=?",(job,)).fetchone()[0]
            check(offset is not None,"Missing initial archive pages",409)
        except (HTTPException,ValueError,TypeError):
            conn.execute("UPDATE archive_follow SET enabled=0,reason=? WHERE job=?",
                         ("Review the saved request and dated listing coverage",job))
            continue
        conn.executemany("INSERT INTO archive_page(job,page,payload,status) VALUES(?,?,?,'QUEUED')",
                         ((job,i+offset,canonical(page)) for i,page in enumerate(pages)))
        conn.execute("UPDATE archive_follow SET through=? WHERE job=?",(label,job))
        return


def claim():
    now=providers.now()
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE archive_page SET status='FAILED',reason='Interrupted' WHERE status='RUNNING' AND lease<=? AND attempts>=3",(now,))
        advance(conn,now)
        row=conn.execute("""SELECT * FROM archive_page WHERE status IN ('QUEUED','RUNNING')
            AND lease<=? AND attempts<3 ORDER BY rowid LIMIT 1""",(now,)).fetchone()
        if row:
            lease=now+1800000
            conn.execute("UPDATE archive_page SET status='RUNNING',lease=?,attempts=attempts+1 WHERE job=? AND page=?",
                         (lease,row["job"],row["page"]))
            return dict(dict(row),lease=lease)


def _fresh_gap(page, payload):
    # Claim can precede dispatch by a worker restart, cancellation or a competing import.
    # Release the writer lock before any provider I/O.
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("""SELECT 1 FROM archive_page WHERE job=? AND page=? AND payload=?
            AND lease=? AND lease>? AND status='RUNNING'""",
            (page["job"], page["page"], page["payload"], page["lease"], providers.now())).fetchone()
        if not current:
            return False
        try:
            return archive_coverage.still_current(conn, payload)
        except (HTTPException, ValueError, KeyError, TypeError):
            return False


async def consume():
    page=await asyncio.to_thread(claim)
    if not page:
        return False
    receipt=reason=None
    try:
        payload = json.loads(page["payload"])
        if len(payload) != 2 and not await asyncio.to_thread(_fresh_gap, page, payload):
            status,reason="FAILED","Coverage changed. Preview gaps again."
        else:
            name,args=payload[:2]
            fn,model={"fx":(imports.download_hours,imports.FXRange),"india":(sources.india,sources.HistoryRange),
                      "company":(imports.company,sources.Stock),"annual":(financials.update,sources.Instrument)}[name]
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



@router.post("/archive/cohort")
def cohort(req: cohorts.Cohort):
    job, count = cohorts.enqueue(req)
    return dict(progress(job), instruments=count)
