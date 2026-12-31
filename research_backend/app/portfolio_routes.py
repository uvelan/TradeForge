"""Offline paper accounts. A running session advances independently of the browser."""

import asyncio
import json
import logging
import zlib
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Query

from .worker_lifecycle import owned_thread
from . import db
from .automation_template import starter
from .historical_import import FEED
from .portfolio_engine import Engine
from .portfolio_risk import Command, Order, Session
from .portfolio_store import audit, create, execute, read, snapshot

router = APIRouter(prefix="/api/paper/portfolios")
log = logging.getLogger(__name__)


@contextmanager
def checked():
    try:
        yield
    except (ValueError, OSError, zlib.error) as exc:
        raise HTTPException(409, str(exc)[:320]) from exc


@router.get("/template")
def template():
    data = starter()
    data["instruments"]["primary"]["source"] = "DUKASCOPY_SAVED"
    data["name"] = "BI5 · EURUSD M1 gap study"
    return data


@router.get("/sources")
def sources():
    return db.rows(
        """SELECT symbol,source_start,source_end,
        json_extract(manifest,'$.quality.first_ms') AS first_ms,json_extract(manifest,'$.quality.last_ms') AS last_ms
        FROM historical_imports WHERE feed_id=? AND symbol IN ('EURUSD','GBPUSD')
        ORDER BY source_start DESC,symbol LIMIT 500""",
        (FEED,),
    )


@router.post("")
def start(config: Session):
    with checked():
        return create(config)


@router.get("")
def index(before: int = Query(2**63 - 1, gt=0, le=2**63 - 1)):
    return db.rows(
        """SELECT s.rowid AS cursor,s.id,s.created_at,json_extract(s.config,'$.name') AS name,p.status,p.error
        FROM paper_sessions s JOIN paper_progress p ON p.session=s.id WHERE s.rowid<? ORDER BY s.rowid DESC LIMIT 50""",
        (before,),
    )


@router.get("/{key}")
def detail(key: str):
    with checked(), db.transaction() as conn:
        conn.execute("BEGIN")
        return snapshot(conn, key)


@router.post("/{key}/preview")
def preview(key: str, order: Order, revision: int = Query(ge=0)):
    with checked(), db.transaction() as conn:
        row, state, _, _, versions = read(conn, key)
        if row["revision"] != revision or row["status"] != "PAUSED":
            raise HTTPException(409, "Pause and refresh before preview")
        return Engine(key, state, versions).preview(order.model_dump(), {})


@router.post("/{key}/commands")
def command(key: str, cmd: Command):
    if cmd.command_id.startswith("worker_"):
        raise HTTPException(422, "Reserved command prefix")
    with checked():
        return execute(key, cmd)


@router.get("/{key}/events")
def history(key: str, before: int = Query(2**31 - 1, gt=0, le=2**31 - 1), category: str = ""):
    groups = {
        "orders": ("SUBMIT", "CANCEL", "REJECT", "EXIT_REQUEST"),
        "fills": ("ENTRY", "REDUCE", "CLOSE"),
        "signals": ("DECISION",),
        "risk": ("HALT", "PROTECT", "UTC_DAY"),
    }
    if category and category not in groups:
        raise HTTPException(422, "Unknown event filter")
    rows = db.rows(
        """SELECT json_remove(payload,'$.trace') AS item,journal_id FROM paper_events
        WHERE session=? AND seq<? AND (?='' OR kind IN (SELECT value FROM json_each(?)))
        ORDER BY seq DESC LIMIT 50""",
        (key, before, category, json.dumps(groups.get(category, ()))),
    )
    return [dict(json.loads(r["item"]), journal_id=r["journal_id"]) for r in rows]


@router.get("/{key}/events/{seq}")
def evidence(key: str, seq: int):
    row = (
        db.one("SELECT payload FROM paper_events WHERE session=? AND seq=?", (key, seq))
        if 0 < seq < 2**31
        else None
    )
    if not row:
        raise HTTPException(404, "Unknown paper event")
    return json.loads(row["payload"])


@router.post("/{key}/audit")
def reconcile(key: str):
    with checked():
        return audit(key)


def step():
    job = db.one("""SELECT session,revision FROM paper_progress WHERE status IN ('RUNNING','LIQUIDATING')
                   AND error IS NULL ORDER BY updated,session LIMIT 1""")
    if not job:
        return False
    rev = job["revision"]
    try:
        execute(
            job["session"],
            Command(command_id=f"worker_{rev:012d}", revision=rev, action="ADVANCE", seconds=60),
            worker=True,
        )
    except Exception as exc:
        if isinstance(exc, HTTPException) and exc.status_code == 409:
            return False
        log.exception("Paper worker stopped at last checkpoint")
        with db.transaction() as conn:
            conn.execute(
                "UPDATE paper_progress SET error=? WHERE session=? AND revision=?",
                (
                    str(exc)[:240]
                    if isinstance(exc, ValueError)
                    else "Replay interrupted. Check sources and retry.",
                    job["session"],
                    rev,
                ),
            )
        return False
    return True


async def supervise(stop):
    while not stop.is_set():
        try:
            if await owned_thread(step):
                continue
        except Exception:
            log.exception("Paper portfolio worker unavailable")
        try:
            await asyncio.wait_for(stop.wait(), 1)
        except TimeoutError:
            pass
