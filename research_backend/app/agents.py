"""Read-only projection of research workers and their immutable observation streams."""
from datetime import UTC, date, datetime

from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from . import (agent_entries, agent_live_ai, agent_model, agent_points, agent_rank, agent_replay, candidate_trials, db, holdings, indicator_routes,
               paper_activation, paper_runtime, shadow_review, study_evidence as store, walk_review)
from . import india_paper
from .markets import history, providers
from .markets.contracts import IST, check
from .markets.instrument_registry import Key
from .smt_clock import transition_instant

router = APIRouter(prefix="/agents", route_class=holdings._PrivateRoute)
router.include_router(india_paper.router)
STREAMS = {"trial": candidate_trials.KIND, "rank": agent_rank.KIND,
           "shadow": shadow_review.KIND, "walk": walk_review.KIND,
           "activation": paper_activation.KIND}
PAGE = 25


def workers(state):
    result = {}
    for name in ("paper", *STREAMS):
        worker = getattr(state, name+"_worker", None)
        health = getattr(worker, "health", "OFF")
        result[name] = dict(health) if isinstance(health, dict) else health
    monitor = getattr(state, "smt_monitor", {})
    config = indicator_routes.monitor_configuration()
    current = monitor.get("result", {}) if config and monitor.get("configuration") == config else {}
    last = current.get("last_poll_at")
    result["smt"] = ("OFF" if not config else "CHECK_FEED" if current.get("error")
                     else "WAITING" if not last else "STALE" if
                     providers.now()-last*1000 > 3000*indicator_routes.MONITOR_INTERVAL_SECONDS
                     else "MONITORING")
    return result, current.get("last_poll_at")


def _progress(conn):
    # Count only admitted sessions, never observations that failed the protocol.
    # Active names end in a hex digest. An indexed range avoids copying every
    # policy into the PostgreSQL adapter's SQLite compatibility layer for LIKE.
    prefix = walk_review.ROOT+"active/"
    keys = conn.execute("SELECT key FROM desk_policy WHERE key>=? AND key<? AND payload<>'' "
                        "ORDER BY key LIMIT 100", (prefix, prefix+"g")).fetchall()
    for key in keys:
        pin, plan, _, last = walk_review._open(conn, key[0])
        if plan:
            yield dict(id=pin, venue=plan["venue"], symbol=plan["symbol"],
                       version=plan["challenger"]["version"], target=plan["sessions"],
                       count=last["count"] if last else 0, registered=plan["registered_ms"],
                       updated=last["decision_ms"] if last else None)


def _paper(request, health):
    if not getattr(request.app.state, "paper_worker", None):
        return []
    try:
        book = paper_runtime.status(request)
    except HTTPException as error:
        if error.status_code not in (403, 409):
            raise
        health["paper"] = "CHECK_OBSERVATION" if error.status_code == 409 else "OFF"
        return []
    health["paper"] = book["state"] if book["state"] in ("PAUSED", "EMERGENCY") else book["health"]
    return [{k: row[k] for k in ("symbol", "venue", "status", "reason", "wins", "attempts",
                                   "net", "currency", "evaluation")} for row in book["lanes"]]


def _signals():
    # Use the same correction and invalidation exclusions as the alert inbox.
    for alert in indicator_routes.active_alerts(PAGE):
        source = alert.get("provenance", {})
        if source.get("authority") != "VERIFIED_MT5_CAPTURE" or not alert.get("transitions"):
            continue
        instant = transition_instant(alert)
        if instant is None:
            continue
        yield dict(id=alert["event_key"], agent="smt", at=instant*1000, venue="FX",
                   symbol=source["primary"]["symbol"], peer=source["comparison"]["symbol"],
                   action=alert["status"], reason=alert["direction"], version=source["timeframe"])


def _trial(key, doc):
    sample = doc["sample"]
    cut = sample["cut"]
    data = cut["assessment"]
    # Only project the public rule fields. Never serialize the session, stream or account.
    variants = [{k: row.get(k) for k in ("version", "role", "status", "reason", "side", "grammar")}
                for row in doc["result"]["trials"]]
    return dict(id=key, agent="trial", symbol=sample["symbol"], venue=cut["item"]["venue"],
                at=data["at_ms"], parent=doc["parent"], action=sample["status"],
                reason=sample.get("reason"), version=doc["implementation"], variants=variants,
                peer=doc["peer"]["symbol"] if doc["peer"] else None,
                features=data.get("features"), trial=key, scale=sample["scale"])


def _ranking(conn, key, doc):
    # The ranker sorts sources by identity while trial_keys retain insertion order.
    pins = {}
    keys = doc["trial_keys"]
    check(0 < len(keys) <= 4, "Invalid ranking cohort", 409)
    placeholders = ",".join("?" for _ in keys)
    batch = conn.execute(f"SELECT id,payload FROM desk_report WHERE kind=? AND id IN ({placeholders})",
                         (candidate_trials.KIND, *keys)).fetchall()
    for pin, raw in batch:
        trial = store.read(pin, candidate_trials.KIND, raw)
        pins[trial["sample"]["cut"]["item"]["identity"]] = pin
    check(len(pins) == len(keys) and set(pins) == {s["identity"] for s in doc["sources"]},
          "Missing ranking input", 409)
    for row in doc["verdict"]["decisions"]:
        yield dict(id=key+"."+row["evidence"], agent="rank", at=doc["at_ms"],
                   recorded=doc["recorded_ms"], symbol=row["symbol"], venue=row["venue"],
                   action=row["disposition"], reason=row["reason"], parent=row["parent"],
                   version=row["version"], side=row["side"], score=row["score_bps"],
                   quality=row["quality"], metrics=doc["metrics"][row["evidence"]],
                   trial=pins[row["identity"]], evidence=row["evidence"])
    # An abstention with no signals still represents work on each instrument.
    evaluated = {r["identity"] for r in doc["verdict"]["decisions"]}
    for item in doc["inputs"]["universe"]:
        if item["identity"] not in evaluated:
            yield dict(id=key+"."+item["identity"], agent="rank", at=doc["at_ms"],
                       recorded=doc["recorded_ms"], symbol=item["symbol"], venue=item["venue"],
                       action="ABSTAIN", reason="NO_SIGNAL", trial=pins[item["identity"]])


def _events(conn, key, name, doc):
    if name == "trial":
        # The paper worker produced this input. Its status is not a fill.
        event = _trial(key, doc)
        yield {k: event[k] for k in ("at", "parent", "venue", "symbol", "action", "reason", "trial")} | {
            "id": key+".paper", "agent": "paper"}
        signalled = sum(v["status"] == "SIGNAL" for v in event["variants"])
        yield dict(event, action="EVALUATED", reason=f"{signalled} signals · {len(event['variants'])} variants")
    elif name == "rank":
        yield from _ranking(conn, key, doc)
    else:
        base = dict(id=key, agent=name, symbol=doc["symbol"], venue=doc["venue"])
        if name == "shadow":
            outcome, plan = doc["outcome"], doc["plan"] or {}
            entry = outcome.get("entry")
            risk = abs(entry-plan["stop"])+plan["cost"] if plan and entry is not None else 0
            yield dict(base, at=doc["decision_ms"], recorded=doc["recorded_ms"], trial=doc["source"],
                       side=doc["side"], action=doc["status"], reason=outcome["reason"],
                       parent=doc["parent"], scale=doc["scale"], entry=entry,
                       stop=plan.get("stop"), target=plan.get("target"), rr=plan.get("min_rr_bps"),
                       net=agent_points._units(outcome["net"], risk), version=doc["version"],
                       comparisons=[dict(version=r["version"], action=r["status"], reason=r["reason"],
                                         net=agent_points._units(r["net"], risk)) for r in doc["comparisons"]])
        elif name == "walk":
            report = doc["report"]
            yield dict(base, at=doc["at_ms"], action=report["verdict"], reason=report["reason"],
                       registered=doc["registered_ms"], report=report)
        else:
            yield dict(base, at=doc["at_ms"], action=doc["action"], reason=doc["reason"],
                       previous=doc["from_rule"], version=doc["to_rule"])


@router.get("/live-ai")
def live_ai():
    try:
        return agent_live_ai.snapshot(providers.now())
    except (OSError, KeyError, ValueError, TypeError, AttributeError, IndexError):
        raise HTTPException(503,"The AI paper ledger could not be verified. Retrying shortly.") from None


@router.get("")
def snapshot(request: Request, stream: str | None = None, before: Key | None = None):
    check((stream is None and before is None) or stream in STREAMS, "Unknown research stream")
    health, poll = workers(request.app.state)
    events, cursors = ([] if stream else list(_signals())), {}
    lanes = _paper(request, health) if not stream else []
    with db.transaction() as conn:
        conn.execute("BEGIN")
        reviews = list(_progress(conn)) if not stream else []
        for name, kind in STREAMS.items():
            if stream and stream != name:
                continue
            batch = store.scan(conn, kind, anchor=before, reverse=True, limit=PAGE+1)
            for key, raw in batch[:PAGE]:
                doc = store.read(key, kind, raw)
                check(doc["mode"] in ("RESEARCH", "SHADOW", "FORWARD", "PAPER"),
                      "Unexpected research mode", 409)
                events.extend(_events(conn, key, name, doc))
            if len(batch) > PAGE:
                cursors[name] = batch[PAGE-1][0]
    return dict(health=health, smt_poll=poll, now=providers.now(), events=events, lanes=lanes, reviews=reviews,
                next=cursors, order_authority=False)


Scope = Literal["NSE","BSE","INDIA","FX","ALL"]


def _check_replay_day(day: date, scope: Scope | None):
    # ALL and unscoped requests can include FX sessions still open in UTC.
    zone = IST if scope in ("NSE", "BSE", "INDIA") else UTC
    check(day < datetime.now(zone).date(), "Choose a previous trading day")


def _scope(sessions, scope):
    return [s for s in sessions if scope in ("ALL",s["venue"])
            or (scope == "INDIA" and s["venue"] != "FX")]


@router.get("/replay")
def replay(day: date, shares: int = Query(1, ge=1, le=1_000_000),
           units: int = Query(1000, ge=1000, le=1_000_000, multiple_of=1000),
           inr: int = Query(10_000_000, ge=100, le=10**10), usd: int = Query(1_000_000, ge=100, le=10**10),
           inr_fee: int | None = Query(None, ge=0, le=10**8), usd_fee: int | None = Query(None, ge=0, le=10**8),
           agreement: bool = False, model_scope: Scope | None = None):
    _check_replay_day(day, model_scope)
    cash = dict(quantity=shares, capital=inr, override=inr_fee)
    forex = dict(quantity=units, capital=usd, override=usd_fee)
    result = agent_replay.replay(day.isoformat(), cash, forex, model_scope or "ALL")
    result["sessions"] = _scope(result["sessions"],model_scope or "ALL")
    agent_entries.enrich(result["sessions"], history.read, cash, forex, agreement)
    if model_scope and not result["truncated"]:
        rows = result["sessions"]
        snapshots = []
        for version in range(agent_model.VERSION,0,-1):
            snapshot = agent_model.saved(rows,cash,forex,model_scope,version=version)
            if snapshot:
                snapshots.append(snapshot)
                if len(snapshots) == 2:
                    break
        result["saved_model"] = snapshots[0] if snapshots else None
        result["previous_model"] = snapshots[1] if len(snapshots)>1 else None
    return result


class ModelRun(BaseModel, extra="forbid"):
    provider: Literal["ollama","openai"]
    scope: Scope
    cloud_consent: bool = False
    day: date
    shares: int = Field(1, ge=1, le=1_000_000)
    units: int = Field(1000, ge=1000, le=1_000_000, multiple_of=1000)
    inr: int = Field(10_000_000, ge=100, le=10**10)
    usd: int = Field(1_000_000, ge=100, le=10**10)
    inr_fee: int | None = Field(None, ge=0, le=10**8)
    usd_fee: int | None = Field(None, ge=0, le=10**8)


@router.get("/models")
def models():
    return agent_model.status()


@router.post("/model-replay")
def model_replay(run: ModelRun):
    _check_replay_day(run.day, run.scope)
    check(run.provider != "openai" or run.cloud_consent, "Confirm OpenAI data sharing for this run.", 403)
    check(agent_model.RUNNING.acquire(blocking=False), "Another model replay is running.", 409)
    try:
        with httpx.Client(timeout=90, trust_env=False, follow_redirects=False) as client:
            decide = agent_model.decision_engine(client,run.provider)
            cash = dict(quantity=run.shares,capital=run.inr,override=run.inr_fee)
            forex = dict(quantity=run.units,capital=run.usd,override=run.usd_fee)
            result = agent_replay.replay(run.day.isoformat(), cash, forex,run.scope)
            rows = _scope(result["sessions"],run.scope)
            check(rows and not result["truncated"], "Complete replay sessions required.", 409)
            agent_entries.enrich(rows,history.read,cash,forex,False,decide=decide)
            return agent_model.save(rows,cash,forex,run.scope,run.provider)
    finally:
        agent_model.RUNNING.release()


@router.get("/chart/{key}")
def chart(key: Key):
    with db.transaction() as conn:
        doc = store.one(conn, candidate_trials.KIND, key)
    sample = doc["sample"]
    data = sample["cut"]["assessment"]
    check(doc["mode"] == "RESEARCH" and data["frame"] == "M1", "Unsupported input", 409)
    bars = [dict(time=b["start_ms"], **{p: b["bid"][p]/sample["scale"]
                for p in ("open", "high", "low", "close")}) for b in data["bars"]
            if b["closed"] and not b.get("gap") and b["end_ms"] <= data["at_ms"]]
    return dict(venue=sample["cut"]["item"]["venue"], symbol=sample["symbol"],
                at=data["at_ms"], scale=sample["scale"], bars=bars, order_authority=False)
