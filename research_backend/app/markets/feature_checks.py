"""Point-in-time warm-up and peer checks for the local rolling recorder."""
import json

from fastapi import APIRouter, HTTPException
from pydantic import Field, model_validator

from .. import db, event_store
from ..indicator_coverage import MarketSchedule, open_intervals
from . import feature_cache, feature_readiness, instrument_registry as registry
from . import providers, stream_plan, stream_store
from .contracts import Input, canonical, check, digest

router = APIRouter(prefix="/features", route_class=registry.RegistryRoute)
KIND = "FEATURE_V1/decision"
LESSON = "capture.readiness.v1"


class Request(Input):
    revision: registry.Key
    primary: registry.Key
    peers: list[registry.Key] = Field(default_factory=list,max_length=3)
    frame: str = Field(max_length=3)
    lookback: int = Field(ge=1,le=200)

    @model_validator(mode="after")
    def validate_scope(self):
        if len(set([self.primary,*self.peers])) != len(self.peers)+1:
            raise ValueError("Use distinct instruments")
        feature_readiness.required_minutes(self.frame,self.lookback)
        return self


def _start(item, stamp):
    if item["venue"] == "FX":
        second = stamp//1000
        intervals = open_intervals(second-7*86400,second+1,MarketSchedule(kind="forex_weekly"))
        return next(a*1000 for a,b in intervals if a <= second < b)
    return next(a for a,b in item["calendar"]["segments"] if a <= stamp < b)


def _point(conn, plan, group, member, at, minutes, window):
    identity = member["identity"]
    stream = group["stream_id"]
    status,items,scope = window
    meta = dict(venue=group["venue"],symbol=member["symbol"],identity=identity,
                session_start_ms=0,active=False,status=status,expected_source_id=None)
    pin = dict(identity=identity,stream_id=stream,mapping_version=member["mapping_version"],
               provider=group["provider"],scale=member["scale"],window=scope,seq=0)
    if status == "OPEN":
        entry = next(item for item in items if item["identity"] == identity)
        session = _start(entry,at)
        meta["session_start_ms"] = session
        # Midnight UTC is not an FX market break. Keep the preceding contiguous history.
        meta["capture_start_ms"] = (max(session,plan["started_ms"]) if entry["venue"] == "FX"
                                    else scope[1])
    empty = dict(seq=0,observed_ms=None,received_ms=None,bid=None,ask=None,source_id=None,bars=[],gaps=[])
    try:
        state = stream_store._load(conn,stream,optional=True)
        if not state:
            if status == "OPEN":
                meta["status"] = "WAITING_FOR_SOURCE"
            return empty|meta,pin
        snapshot = feature_cache.read(conn,stream,identity,at_ms=at,minutes=minutes)
    except HTTPException as error:
        if error.status_code not in (404,409):
            raise
        meta["status"] = "RECOVERY_REQUIRED"
        return empty|meta,pin
    pin.update(seq=snapshot["seq"],generation=state["generation"],checkpoint=state["checkpoint"])
    meta.update(active=stream_store._active(state,at),expected_source_id=state["source_id"])
    if (snapshot["seq"] != state["seq"] or snapshot["cursor"] != state["cursor"]
            or snapshot["checkpoint"] != state["checkpoint"]):
        meta.update(active=False,status="STREAM_BEHIND")
    elif snapshot["generation"] != state["generation"]:
        meta.update(active=False,status="WAITING_FOR_SOURCE")
    return snapshot|meta,pin


def assess(conn, req, at):
    """Read all legs within the same repeatable snapshot. Never fill from a fallback source."""
    plan = stream_plan.read(conn)
    check(plan["revision"]==req.revision,"Observation plan changed. Reload it before checking.",409)
    minutes = feature_readiness.required_minutes(req.frame,req.lookback)
    lookup = {m["identity"]:(g,m) for g in plan["groups"] for m in g["members"]}
    values, pins, windows = [], [], {}
    for key in [req.primary,*req.peers]:
        if key not in lookup:
            values.append(None)
            pins.append(dict(identity=key,seq=0))
            continue
        group,member = lookup[key]
        stream = group["stream_id"]
        if stream not in windows:
            windows[stream] = stream_plan.window(conn,plan,group,at)
        snapshot,pin = _point(conn,plan,group,member,at,minutes,windows[stream])
        values.append(snapshot)
        pins.append(pin)
    result = feature_readiness.evaluate(values[0],values[1:],at_ms=at,frame=req.frame,lookback=req.lookback)
    return dict(version=1,request=req.model_dump(),at_ms=at,legs=pins,assessment=result,
                lesson=LESSON,order_authority=False)


@router.post("/check")
def review(req: Request):
    # A long read must not hold the writer lock. Pin what was known when the
    # comparison started and label the saved result as a historical assessment.
    with db.transaction() as conn:
        conn.execute("BEGIN")
        stream_plan.read(conn)
        body = assess(conn,req,providers.now())
    key = digest([KIND,body])
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        check(stream_plan.read(conn)["revision"] == req.revision, "Observation plan changed",409)
        stamp = providers.now()
        check(stamp >= body["at_ms"], "Clock moved backwards during feature review",409)
        stored = conn.execute("SELECT payload FROM desk_report WHERE id=? AND kind=?", (key,KIND)).fetchone()
        if stored:
            check(stored[0]==canonical(body),"Readiness evidence mismatch",409)
        else:
            conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)",(key,KIND,stamp,canonical(body)))
            result = body["assessment"]
            primary = result["primary"]
            event_store.emit(conn,key=key,at_ms=stamp,mode="RESEARCH",severity="INFO",lesson=LESSON,
                             stage="FEATURES_READY" if result["ready"] else "FEATURES_BLOCKED",
                             venue=primary.get("venue"),symbol=primary.get("symbol"),
                             reason=None if result["ready"] else result["reasons"][0])
    return dict(body,id=key)


@router.get("/{key}")
def replay(key: registry.Key):
    with db.transaction() as conn:
        row = conn.execute("SELECT payload FROM desk_report WHERE id=? AND kind=?",(key,KIND)).fetchone()
    check(row,"No saved feature assessment",404)
    try:
        body = json.loads(row[0])
        check(digest([KIND,body])==key and body["order_authority"] is False,"Readiness evidence mismatch",409)
    except (TypeError,ValueError,KeyError):
        raise HTTPException(409,"Readiness evidence mismatch") from None
    return dict(body,id=key)
