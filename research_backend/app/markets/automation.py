"""Opt-in local research jobs. Work with snapshots and never order capabilities."""
import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import Field, model_validator

from .. import db
from . import acquisition, calendar, financials, imports, learning, providers, sources, validation, review
from .contracts import IST, Input, canonical, check, digest

router=APIRouter()


class Schedule(Input):
    venue: Literal["NSE","BSE"]
    enabled: bool
    assets: list[sources.Stock] = Field(default_factory=list,max_length=12)
    refresh_external: bool=False
    annual: bool=False
    coach: bool=False
    post_open: bool=False
    learning_review: bool=True
    research_provider: Literal["UPSTOX", "KITE_NSE", "KITE_BSE"] | None = None

    @model_validator(mode="after")
    def scope(self):
        if self.research_provider and self.research_provider not in ("UPSTOX", "KITE_" + self.venue):
            raise ValueError("Choose the matching exchange for the offline research review")
        if len({a.symbol for a in self.assets})!=len(self.assets) or any(a.venue!=self.venue for a in self.assets):
            raise ValueError("Each symbol must be unique and match the venue")
        if self.annual and (not self.refresh_external or self.venue!="NSE"):
            raise ValueError("Financial updates require external NSE research")
        return self


@router.post("/schedule")
def configure(spec: Schedule):
    if spec.enabled and spec.coach:
        check(providers.env("OLLAMA_MODEL") and not providers.env("OLLAMA_MODEL").endswith(":cloud"),
              "Choose an installed local model first",409)
    with db.transaction() as conn:
        conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",
                     ("schedule/"+spec.venue,canonical(spec.model_dump())))
    return spec


@router.get("/schedule")
def status(venue: Literal["NSE","BSE"]):
    row=db.one("SELECT payload FROM desk_policy WHERE key=?",("schedule/"+venue,))
    actual=Schedule.model_validate_json(row["payload"]).model_dump() if row else dict(enabled=False,venue=venue)
    jobs=db.rows("""SELECT id,created,json_extract(payload,'$.day') AS day,
        json_extract(payload,'$.phase') AS phase,json_extract(payload,'$.skip') AS skip,json_extract(payload,'$.failures') AS failures
        FROM desk_report WHERE kind=? ORDER BY rowid DESC LIMIT 14""",("ROUTINE_"+venue,))
    now=datetime.fromtimestamp(providers.now()/1000,IST)
    item=calendar.schedule(venue,now.date())
    reason="Unknown schedule" if not item else "Exchange closed" if item.closed else ""
    next_due=None
    if not actual["enabled"]:
        reason="Schedule disabled"
    for offset in range(32 if actual["enabled"] else 0):
        day=now.date()+timedelta(days=offset)
        candidate=calendar.schedule(venue,day)
        if not candidate:
            break
        if not candidate.closed:
            completed={j["phase"] for j in jobs if j["day"]==day.isoformat()}
            for name,a,b in windows(candidate):
                if (name=="OPEN_REVIEW" and not actual.get("post_open")) or name in completed:
                    continue
                if now<b:
                    next_due=max(a,now).isoformat(timespec="seconds")
                    break
            if next_due:
                break
    return dict(schedule=actual,jobs=jobs,calendar=item,skip=reason,next_due=next_due)


def windows(item):
    if item is None or item.closed:
        return []
    day=datetime.fromisoformat(item.day).date()
    def instant(value):
        return datetime.fromisoformat(day.isoformat()+"T"+value).replace(tzinfo=IST)
    start=instant(item.start)
    end=instant(item.breaks[0][0] if item.breaks else item.end)
    return [("PREMARKET",start-timedelta(minutes=30),start),
            ("OPEN_REVIEW",start+timedelta(minutes=6),min(start+timedelta(minutes=30),end))]


def due(spec,now):
    if not spec.enabled:
        return []
    phases=[]
    minute=now.hour*60+now.minute
    item=calendar.schedule(spec.venue,now.date())
    for phase,a,b in windows(item):
        if a<=now<b and (phase=="PREMARKET" or spec.post_open):
            phases.append(phase)
    if spec.learning_review and minute>=1080:
        phases.append("REVIEW")
    return [phase for phase in phases if not db.one("""SELECT 1 FROM desk_report WHERE kind=?
        AND json_extract(payload,'$.day')=? AND json_extract(payload,'$.phase')=? LIMIT 1""",
        ("ROUTINE_"+spec.venue,now.date().isoformat(),phase))]


def _allowed(conn, spec, day, phase, lease):
    from ..job_ownership import permits
    if not permits(conn, "ROUTINE", spec.venue, lease):
        return False
    if lease is None:
        return True
    from ..venue_clock import india
    now = providers.now()
    rule, phases = india(conn, spec, datetime.fromtimestamp(now / 1000, IST))
    return (not spec.coach and not spec.refresh_external and rule is not None
            and rule.day == day == lease["session"] and phase == lease["phase"]
            and any(name == phase and start <= now < end for name, start, end in phases))


def claim(spec,day,phase,lease=None):
    now=providers.now()
    token=uuid4().hex
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not _allowed(conn, spec, day, phase, lease):
            return None
        if conn.execute("""SELECT 1 FROM desk_report WHERE kind=? AND json_extract(payload,'$.day')=?
            AND json_extract(payload,'$.phase')=?""",("ROUTINE_"+spec.venue,day,phase)).fetchone():
            return None
        if spec.research_provider:
            from .. import research_jobs
            if day != datetime.fromtimestamp(now / 1000, IST).date().isoformat():
                return None
            intent_id = research_jobs.intent(conn, spec, phase, now)
            if research_jobs.reconcile(conn, intent_id, now)["action"] != "COLLECT":
                return None
        result=conn.execute("""INSERT INTO routine_claim VALUES(?,?,?,?,1,?,NULL)
            ON CONFLICT(venue,day,phase) DO UPDATE SET expires=excluded.expires,
            attempts=attempts+1,token=excluded.token
            WHERE receipt IS NULL AND attempts<3 AND expires<=?""",
            (spec.venue,day,phase,now+300000,token,now))
        return token if result.rowcount else None


def publish(spec,day,phase,token,results,failures,lease=None):
    kind="ROUTINE_"+spec.venue
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        check(_allowed(conn, spec, day, phase, lease), "Job owner or session changed", 409)
        now=providers.now()
        payload=dict(phase=phase,day=day,run_at=now,schedule=digest(spec.model_dump()),
                     results=dict(results),failures=failures,routing=False)
        if phase in ("PREMARKET","OPEN_REVIEW"):
            item=calendar.schedule(spec.venue,datetime.fromisoformat(day).date())
            watch=results.get("watchlist",{})
            asof=watch.get("asof",now)
            eligible=any(name==phase and a.timestamp()*1000<=asof<=now<b.timestamp()*1000
                         for name,a,b in windows(item))
            if not eligible or now-asof>(10000 if phase=="OPEN_REVIEW" else 300000):
                payload["results"].pop("watchlist",None)
                payload["results"].pop("specialists",None)
                payload["results"].pop("research_v2",None)
                payload["skip"]="Market window changed, expired or unverified"
            payload["calendar"]=item.model_dump() if item else None
        key=digest([kind,payload])
        current=conn.execute("SELECT payload FROM desk_policy WHERE key=?",("schedule/"+spec.venue,)).fetchone()
        check(current and Schedule.model_validate_json(current[0])==spec and spec.enabled,
              "Schedule changed before publication",409)
        check(conn.execute("""UPDATE routine_claim SET receipt=? WHERE venue=? AND day=?
            AND phase=? AND token=? AND receipt IS NULL AND expires>?""",
            (key,spec.venue,day,phase,token,now)).rowcount,"Routine lease expired",409)
        conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)",(key,kind,now,canonical(payload)))
        if spec.research_provider:
            from .. import research_jobs
            check(day == datetime.fromtimestamp(now / 1000, IST).date().isoformat(), "Routine day changed", 409)
            intent_id = research_jobs.intent(conn, spec, phase, now)
            research_jobs.reconcile(conn, intent_id, now)
    return dict(payload,id=key)


async def collect(spec,day,phase,lease=None):
    token=await asyncio.to_thread(claim,spec,day,phase,lease)
    if not token:
        return None
    venue=spec.venue
    failures={}
    results={}
    async def gather(name,fn,*args):
        try:
            response=await fn(*args)
            results[name]=response.get("id",response) if isinstance(response,dict) else response
        except HTTPException as exc:
            failures[name]=str(exc.detail)[:160]
        except Exception:
            failures[name]="No usable response"
    if phase in ("PREMARKET","OPEN_REVIEW"):
        current=calendar.schedule(venue,datetime.fromisoformat(day).date())
        if not current or current.closed:
            return publish(spec,day,phase,token,{},{"calendar":"Closed or unverified"},lease)
        if spec.refresh_external and phase=="PREMARKET":
            await gather("calendar",sources.sync_calendar,day)
            current=calendar.schedule(venue,datetime.fromisoformat(day).date())
            if not current or current.closed:
                return publish(spec,day,phase,token,{},{"calendar":"Closed or unverified"})
            if venue=="NSE":
                await gather("flows",imports.flows)
                await gather("announcements",imports.exchange_announcements)
                previous=calendar.previous_session(venue,datetime.fromisoformat(day).date())
                if previous:
                    await gather("delivery",imports.activity,previous.isoformat())
                else:
                    failures["delivery"]="No verified preceding session"
            for asset in spec.assets:
                current=await asyncio.to_thread(db.one,"SELECT payload FROM desk_policy WHERE key=?",("schedule/"+venue,))
                if not current or Schedule.model_validate_json(current["payload"])!=spec:
                    failures["schedule"]="Changed during refresh"
                    break
                await gather(asset.symbol,imports.company,asset)
                if spec.annual:
                    await gather(asset.symbol+" annual",financials.update,asset)
        results["watchlist"]=await asyncio.to_thread(learning.premarket,venue)
        watch = results["watchlist"]
        if watch.get("rows") and watch.get("asof"):
            from .research_lab import desk
            try:
                results["specialists"] = await asyncio.to_thread(
                    desk, venue, [r["symbol"] for r in watch["rows"][:12]], watch["asof"])
            except (HTTPException, KeyError, ValueError):
                failures["specialists"] = "Dated evidence unavailable"
            if phase == "PREMARKET" and spec.research_provider:
                from .research_routes import scheduled_review
                try:
                    symbols = sorted({r["symbol"] for r in watch["rows"][:12]})
                    results["research_v2"] = await asyncio.to_thread(
                        scheduled_review, venue, spec.research_provider, day, symbols)
                except (HTTPException, KeyError, ValueError):
                    failures["research_v2"] = "Previous-session evidence unavailable"
    else:
        results["coaching"]=await asyncio.to_thread(learning.progress,venue,day)
        results["drift"]=await asyncio.to_thread(validation.drift,venue)
        if spec.coach and results["coaching"]["periods"]["weekly"]["cases"]:
            await gather("lesson",review.complete,{"role":"user","content":canonical(dict(
                instruction="Review the recorded losing paper exercises and repeated process flags. "
                "Reference the study IDs. Give one drill with the sample size. Do not pool overlapping scenarios.",
                evidence=results["coaching"]))})
    return await asyncio.to_thread(publish,spec,day,phase,token,results,failures,lease)


async def supervise(stop):
    from .. import research_jobs
    from .fundamentals import evaluate_alerts
    next_check=0
    while not stop.is_set():
        delay=60
        if asyncio.get_running_loop().time()>=next_check:
            next_check=asyncio.get_running_loop().time()+60
            try:
                await asyncio.to_thread(research_jobs.reconcile_pending, providers.now())
            except Exception:
                logging.exception("Research receipt recovery failed")
            try:
                await asyncio.to_thread(evaluate_alerts)
            except Exception:
                logging.exception('Watchlist evaluation failed')
        try:
            rows=await asyncio.to_thread(db.rows,"SELECT payload FROM desk_policy WHERE key LIKE 'schedule/%'")
            for row in rows:
                spec=Schedule.model_validate_json(row["payload"])
                now=datetime.now(IST)
                for phase in await asyncio.to_thread(due,spec,now):
                    if not stop.is_set():
                        await collect(spec,now.date().isoformat(),phase)
            if not stop.is_set() and await acquisition.consume():
                delay=2
        except Exception:
            logging.exception("Research schedule failed")
        try:
            await asyncio.wait_for(stop.wait(),delay)
        except TimeoutError:
            pass
