"""Opt-in local research jobs. Work with snapshots and never order capabilities."""
import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field, model_validator

from .. import db
from . import financials, imports, learning, providers, sources, tape, validation, review
from .contracts import IST, Input, canonical, check, digest

router=APIRouter()


class Schedule(Input):
    venue: Literal["NSE","BSE"]
    enabled: bool
    assets: list[sources.Stock] = Field(default_factory=list,max_length=12)
    refresh_external: bool=False
    annual: bool=False
    coach: bool=False

    @model_validator(mode="after")
    def scope(self):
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
    actual=json.loads(row["payload"]) if row else dict(enabled=False,venue=venue)
    jobs=db.rows("""SELECT id,created,json_extract(payload,'$.day') AS day,
        json_extract(payload,'$.phase') AS phase,json_extract(payload,'$.failures') AS failures
        FROM desk_report WHERE kind=? ORDER BY rowid DESC LIMIT 14""",("ROUTINE_"+venue,))
    return dict(schedule=actual,jobs=jobs)


def due(spec,now):
    if not spec.enabled:
        return []
    phases=[]
    minute=now.hour*60+now.minute
    if now.weekday()<5 and 525<=minute<555:
        phases.append("PREMARKET")
    if minute>=1080:
        phases.append("REVIEW")
    return [phase for phase in phases if not db.one("""SELECT 1 FROM desk_report WHERE kind=?
        AND json_extract(payload,'$.day')=? AND json_extract(payload,'$.phase')=? LIMIT 1""",
        ("ROUTINE_"+spec.venue,now.date().isoformat(),phase))]


async def collect(spec,day,phase):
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
    if phase=="PREMARKET":
        if spec.refresh_external:
            await gather("calendar",sources.sync_calendar,day)
            if venue=="NSE":
                await gather("flows",imports.flows)
                previous=datetime.fromisoformat(day).date()-timedelta(days=1)
                while previous.weekday()>4:
                    previous-=timedelta(days=1)
                await gather("delivery",imports.activity,previous.isoformat())
            for asset in spec.assets:
                current=await asyncio.to_thread(db.one,"SELECT payload FROM desk_policy WHERE key=?",("schedule/"+venue,))
                if not current or json.loads(current["payload"])!=spec.model_dump():
                    failures["schedule"]="Changed during refresh"
                    break
                await gather(asset.symbol,imports.company,asset)
                if spec.annual:
                    await gather(asset.symbol+" annual",financials.update,asset)
        results["watchlist"]=await asyncio.to_thread(learning.premarket,venue)
    else:
        results["coaching"]=await asyncio.to_thread(learning.progress,venue,day)
        results["drift"]=await asyncio.to_thread(validation.drift,venue)
        if spec.coach and results["coaching"]["periods"]["weekly"]["cases"]:
            await gather("lesson",review.complete,{"role":"user","content":canonical(dict(
                instruction="Review the recorded losing paper exercises and repeated process flags. "
                "Reference the study IDs. Give one drill with the sample size. Do not pool overlapping scenarios.",
                evidence=results["coaching"]))})
    return await asyncio.to_thread(tape.report,"ROUTINE_"+venue,dict(phase=phase,day=day,
        run_at=providers.now(),schedule=digest(spec.model_dump()),results=results,failures=failures,routing=False))


async def supervise(stop):
    while not stop.is_set():
        try:
            rows=await asyncio.to_thread(db.rows,"SELECT payload FROM desk_policy WHERE key LIKE 'schedule/%'")
            for row in rows:
                spec=Schedule.model_validate_json(row["payload"])
                now=datetime.now(IST)
                for phase in await asyncio.to_thread(due,spec,now):
                    if not stop.is_set():
                        await collect(spec,now.date().isoformat(),phase)
        except Exception:
            logging.exception("Research schedule failed")
        try:
            await asyncio.wait_for(stop.wait(),60)
        except TimeoutError:
            pass
