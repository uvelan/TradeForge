"""Opt-in recording simulation. Every start binds one immutable strategy revision."""

import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from . import automation_worker as worker
from . import db, quote_recording
from .automation_plans import router as plan_router
from .automation_source import (
    POLICY,
    SOURCE,
    binding,
    requirements,
    validate,
    warmup_minutes,
)
from .automation_template import starter
from .strategy_evaluation_sources import EVALUATOR_VERSION
from .strategy_routes import current

router = APIRouter(prefix="/api/automation")
router.include_router(plan_router)
router.get("/template")(starter)
MAX_ID = 2**63 - 1


class Binding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    recording_id: str = Field(max_length=64)
    strategy_id: str = Field(max_length=64)
    version: int = Field(gt=0, le=MAX_ID)
    version_id: str = Field(max_length=64)
    configuration_fingerprint: str = Field(max_length=128)
    london: bool = False


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=0, lt=MAX_ID)
    selection: Binding | None


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["pause", "resume", "retry", "stop"]
    generation: int = Field(ge=0, lt=MAX_ID)


def check(conn, item):
    row = current(conn, item.strategy_id, item.version)
    if (
        current(conn, item.strategy_id)["status"] == "ARCHIVED"
        or row["version_id"] != item.version_id
        or row["configuration_fingerprint"] != item.configuration_fingerprint
    ):
        raise HTTPException(409, "Archived strategy or changed version. Refresh your selection.")
    try:
        strategy = validate(row, item.london)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    info = quote_recording.read_detail(conn, item.recording_id)
    if not info.get("ticks") or not info["feed_id"]:
        raise HTTPException(409, "Choose a tick recording with an established feed")
    lanes = [(binding(strategy, role).symbol, frame) for role, frame in requirements(strategy, item.london)]
    symbols = sorted({symbol for symbol, _ in lanes})
    if not set(symbols).issubset(info["symbols"]):
        raise HTTPException(409, "Missing required symbols. Need " + ", ".join(symbols))
    return {
        "source": SOURCE,
        "policy": POLICY,
        "evaluator": EVALUATOR_VERSION,
        "symbols": symbols,
        "lanes": lanes,
        "calendar": strategy.instruments.calendar.model_dump(),
        "feed_id": info["feed_id"],
        "side": "BID",
        "warmup": warmup_minutes(strategy),
        "start": info["ticks"]["from_ms"],
        "origin": "MONITOR" if info["state"] == "RUNNING" else "SCAN",
    }


@router.post("/compatibility")
def compatibility(item: Binding):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return check(conn, item)


@router.post("/runs")
def start(item: Binding):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        selection = check(conn, item)
        return worker.enqueue(
            conn,
            item.recording_id,
            item.version_id,
            selection["feed_id"],
            item.london,
            selection["origin"],
            selection["start"],
        )


def latest(conn):
    row = conn.execute("SELECT * FROM automation_policies ORDER BY revision DESC LIMIT 1").fetchone()
    if not row:
        return {"revision": 0, "enabled": False}
    latest_version = conn.execute(
        """SELECT status FROM strategy_versions WHERE strategy_id=
        (SELECT strategy_id FROM strategy_versions WHERE version_id=?) ORDER BY version DESC LIMIT 1""",
        (row["version_id"],),
    ).fetchone()
    active = bool(
        row["enabled"] and row["policy"] == POLICY and latest_version and latest_version[0] != "ARCHIVED"
    )
    return dict(row, enabled=active, symbols=json.loads(row["symbols"]))


@router.get("/policy")
def policy():
    with db.transaction() as conn:
        return latest(conn)


@router.post("/policy")
def configure(request: Policy):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        old = latest(conn)
        if old["revision"] != request.revision:
            raise HTTPException(409, "Monitoring settings changed. Refresh before saving.")
        item = request.selection
        if not item and not old["enabled"]:
            return old
        cfg = check(conn, item) if item else old
        conn.execute(
            "INSERT INTO automation_policies VALUES(?,?,?,?,?,?,?,?)",
            (
                request.revision + 1,
                item.version_id if item else old["version_id"],
                bool(item),
                item.london if item else old["london"],
                cfg["feed_id"],
                json.dumps(cfg["symbols"]),
                worker.now_ms(),
                POLICY,
            ),
        )
        return latest(conn)


@router.post("/runs/{key}/control")
def control(key: int, request: Command):
    states, dest = {
        "pause": (("RUNNING",), "PAUSED"),
        "resume": (("PAUSED",), "RUNNING"),
        "retry": (("ERROR",), "RUNNING"),
        "stop": (("RUNNING", "PAUSED", "ERROR"), "STOPPED"),
    }[request.action]
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = read_run(conn, key)
        if row["generation"] != request.generation or row["status"] not in states:
            raise HTTPException(409, "Run changed. Refresh before issuing the command.")
        conn.execute(
            """UPDATE automation_runs SET status=?,generation=generation+1,reason=NULL,retries=retries+?,updated_ms=?
                        WHERE id=?""",
            (dest, request.action == "retry", worker.now_ms(), key),
        )
        return read_run(conn, key)


RUN = """SELECT a.*,v.strategy_id,v.version,json_extract(v.definition,'$.name') AS name,v.configuration_fingerprint
         FROM automation_runs a JOIN strategy_versions v USING(version_id)"""


def read_run(conn, key):
    row = conn.execute(RUN + " WHERE a.id=?", (key,)).fetchone() if 0 < key <= MAX_ID else None
    if not row:
        raise HTTPException(404, "Unknown automation run")
    return dict(row)


@router.post("/runs/{key}/compare")
def scan_matching(key: int):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        run = read_run(conn, key)
        if run["origin"] != "MONITOR" or run["policy"] != POLICY:
            raise HTTPException(409, "Requires a monitor with the current evaluator policy")
        selection = check(
            conn,
            Binding(
                **{
                    k: run[k]
                    for k in (
                        "recording_id",
                        "strategy_id",
                        "version",
                        "version_id",
                        "configuration_fingerprint",
                    )
                },
                london=bool(run["london"]),
            ),
        )
        if selection["origin"] != "SCAN" or run["feed_id"] != selection["feed_id"]:
            raise HTTPException(409, "Requires a finished recording with the original feed")
        return worker.enqueue(
            conn,
            run["recording_id"],
            run["version_id"],
            run["feed_id"],
            run["london"],
            "SCAN",
            selection["start"],
        )


@router.get("/runs")
def runs(
    recording_id: str = "",
    version_id: str = "",
    origin: Literal["MONITOR", "SCAN", ""] = "",
    before: int = Query(MAX_ID, ge=1, le=MAX_ID),
):
    return db.rows(
        RUN
        + """ WHERE (?='' OR recording_id=?) AND (?='' OR a.version_id=?)
        AND (?='' OR origin=?) AND a.id<? ORDER BY a.id DESC LIMIT 40""",
        (recording_id, recording_id, version_id, version_id, origin, origin, before),
    )


def compare(conn, run):
    other = conn.execute(
        """SELECT id,status FROM automation_runs WHERE recording_id=? AND version_id=?
        AND london=? AND policy=? AND origin!=?""",
        tuple(run[k] for k in ("recording_id", "version_id", "london", "policy", "origin")),
    ).fetchone()
    if not other:
        return
    pairs = conn.execute(
        """SELECT closed_ms,max(CASE WHEN run_id=? THEN decision_id END) AS a,
        max(CASE WHEN run_id=? THEN decision_id END) AS b FROM automation_steps
        WHERE run_id IN (?,?) GROUP BY closed_ms ORDER BY closed_ms""",
        (run["id"], other["id"], run["id"], other["id"]),
    )
    equal = missing = different = 0
    first = None
    for close, a, b in pairs:
        if not a or not b:
            missing += 1
        elif a == b:
            equal += 1
        else:
            different += 1
            if not first:
                left, right = [
                    json.loads(
                        conn.execute("SELECT payload FROM automation_decisions WHERE id=?", (d,)).fetchone()[
                            0
                        ]
                    )
                    for d in (a, b)
                ]
                fields = sorted(k for k in left.keys() | right.keys() if left.get(k) != right.get(k))
                first = {
                    "closed_ms": close,
                    "decisions": [a, b],
                    "fields": fields,
                    "rules": [left.get("rules"), right.get("rules")],
                }
    return {
        "other": other["id"],
        "status": other["status"],
        "equal": equal,
        "missing": missing,
        "different": different,
        "first": first,
    }


@router.get("/runs/{key}")
def detail(key: int, state: str = "", before: int = Query(MAX_ID, ge=1, le=MAX_ID)):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        run = read_run(conn, key)
        stats = conn.execute(
            """SELECT d.state,count(*) AS n,max(s.elapsed_ms) AS ms,
            count(r.decision_id) AS reviewed FROM automation_steps s JOIN automation_decisions d ON d.id=s.decision_id
            LEFT JOIN automation_resolutions r ON r.decision_id=d.id WHERE s.run_id=? GROUP BY d.state""",
            (key,),
        )
        items = conn.execute(
            """SELECT d.id,d.closed_ms,d.state,d.reason,d.position,d.end_ms,d.committed_ms,
            s.elapsed_ms,s.published_ms,r.kind FROM automation_steps s JOIN automation_decisions d ON d.id=s.decision_id
            LEFT JOIN automation_resolutions r ON r.decision_id=d.id
            WHERE s.run_id=? AND s.closed_ms<? AND (?='' OR d.state=?) ORDER BY s.closed_ms DESC LIMIT 40""",
            (key, before, state, state),
        )
        return {
            "run": run,
            "stats": list(map(dict, stats)),
            "items": list(map(dict, items)),
            "comparison": compare(conn, run),
        }
