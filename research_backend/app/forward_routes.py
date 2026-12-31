"""Local paper-only forward desk. Observes a separate recorder, never starts one."""

import asyncio
import logging
from time import monotonic, sleep

from fastapi import APIRouter, HTTPException, Query

from .worker_lifecycle import owned_thread
from . import db
from . import forward_store as store
from .automation_template import starter
from .forward_engine import (
    TERMINAL,
    Desk,
    Request,
    comparison,
    freshness,
    performance,
    transition,
)
from .portfolio_risk import Command, Order, mark
from .portfolio_routes import checked

router = APIRouter(prefix="/api/paper/forward")
log = logging.getLogger(__name__)


@router.get("/sources")
def sources():
    return db.rows("""SELECT r.id,r.state,r.feed_id,r.symbols,r.started_ms,r.samples,t.cursor_ms,r.deadline_ms,
        EXISTS (SELECT 1 FROM forward_runs f WHERE f.recording=r.id AND mode='FORWARD') AS attached
        FROM quote_recordings r JOIN tick_runs t ON r.id=t.recording_id
        WHERE t.parent_id IS NULL AND r.state IN ('RUNNING','COMPLETE') AND r.feed_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM json_each(r.symbols) WHERE value NOT IN ('EURUSD','GBPUSD'))
        ORDER BY r.started_ms DESC LIMIT 100""")


@router.get("/template")
def template():
    return starter()


@router.post("")
def create(request: Request):
    with checked():
        return store.create(request)


@router.get("")
def accounts(before: int = Query(2**63 - 1, ge=1, le=2**63 - 1)):
    return db.rows(
        """SELECT f.id,f.rowid AS cursor,f.created,f.mode,f.recording,
        json_extract(f.spec,'$.request.name') AS name,h.status,h.error
        FROM forward_runs f JOIN forward_heads h ON f.id=h.run
        WHERE f.rowid<? ORDER BY f.rowid DESC LIMIT 100""",
        (before,),
    )


@router.get("/{key}")
def detail(key: str):
    with checked(), db.transaction() as conn:
        conn.execute("BEGIN")
        row, spec, state = store.read(conn, key)
        rec = store.source(conn, row["recording"])
        stamp = store.now()
        current = (
            row["mode"] == "FORWARD"
            and rec["state"] == "RUNNING"
            and rec["feed_id"] == spec["feed"]
            and not rec["last_error"]
            and freshness(state, stamp)
        )
        return {
            "id": key,
            "name": spec["request"]["name"],
            "mode": row["mode"],
            "revision": row["revision"],
            "chain": row["chain"],
            "error": row["error"],
            "feed": spec["feed"],
            "source": row["recording"],
            "source_status": rec["state"],
            "source_attempt": rec["attempts"],
            "current": current,
            "entries": bool(
                current
                and state["status"] == "RUNNING"
                and not row["error"]
                and rec["attempts"] == state["attempt"]
                and state["cursor"] <= stamp < state["end_ms"]
            ),
            "strategies": [
                {k: v[k] for k in ("name", "version_id", "first", "version")}
                for v in spec["versions"]
            ],
            "state": {
                k: v for k, v in state.items() if k not in ("minutes", "strategies")
            },
            "book": mark(state),
            "metrics": performance(state),
            "benchmark": comparison(state, spec["benchmark"]),
        }


def synchronized(operation, *args):
    """Allow one worker cycle before rejecting a single-window publication race.

    WindowPending can only be raised before a mutation. Each attempt releases
    its transaction before waiting and revalidates the original operator revision,
    request ID, clock, source and risk rules from a fresh database snapshot.
    """
    deadline = monotonic() + 0.8
    pending = None
    while True:
        try:
            return operation(*args)
        except store.WindowPending as exc:
            if pending is not None and pending != exc.attempt:
                raise
            pending = exc.attempt
            if monotonic() + 0.05 > deadline:
                raise
            sleep(0.05)
            if monotonic() >= deadline:
                raise


def preview_snapshot(key, order, revision):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        row, spec, s = store.read(conn, key)
        if revision != s["operator"] or s["status"] != "RUNNING":
            raise ValueError("Refresh the account first")
        store.tradable(row, spec, s, store.source(conn, row["recording"]), store.now())
        return Desk(key, s, spec).preview(order.model_dump(), {})


@router.post("/{key}/preview")
def preview(key: str, order: Order, revision: int = Query(ge=0)):
    with checked():
        return synchronized(preview_snapshot, key, order, revision)


@router.post("/{key}/commands")
def command(key: str, cmd: Command):
    with checked():
        if cmd.action == "ORDER":
            return synchronized(store.command, key, cmd)
        return store.command(key, cmd)


@router.get("/{key}/events")
def events(key: str, before: int = Query(2**63 - 1, ge=1, le=2**63 - 1)):
    return db.rows(
        """SELECT seq,revision,json_extract(payload,'$.ms') AS ms,json_extract(payload,'$.kind') AS kind,
        json_extract(payload,'$.symbol') AS symbol,json_extract(payload,'$.reason') AS reason,
        json_extract(payload,'$.quantity') AS quantity,json_extract(payload,'$.price') AS price,
        json_extract(payload,'$.net') AS net,json_extract(payload,'$.state') AS state,
        json_extract(payload,'$.order_id') AS order_id,json_extract(payload,'$.fee') AS fee
        FROM forward_events WHERE run=? AND seq<? ORDER BY seq DESC LIMIT 50""",
        (key, before),
    )


@router.post("/{key}/audit")
def audit(key: str):
    with checked():
        return store.audit(key)


def block(job, reason):
    # Fence in-flight evaluations. A single damaged account must not stall the others.
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row, spec, s = store.read(conn, job["run"])
            if row["revision"] != job["revision"] or s["status"] in TERMINAL:
                return
            if not s["halt"]:
                action = {
                    "kind": "STOP",
                    "stamp": store.now(),
                    "reason": "BLOCKED: " + reason[:180],
                }
                ledger = transition(job["run"], spec, s, action, [])
                store.publish(conn, row, s, action, ledger)
                return
        except (KeyError, ValueError, TypeError):
            log.exception("Cannot advance damaged forward checkpoint")
        if conn.execute(
            "UPDATE forward_heads SET error=? WHERE run=? AND revision=? AND error IS NULL",
            (reason[:200], job["run"], job["revision"]),
        ).rowcount:
            store.notify(
                conn, "FORWARD", job["run"], "Verification required · " + reason[:180]
            )


def process(mode="FORWARD"):
    jobs = db.rows(
        """SELECT h.run,h.revision FROM forward_heads h JOIN forward_runs f ON h.run=f.id
        WHERE h.status IN ('RUNNING','PAUSED','LIQUIDATING') AND h.error IS NULL AND f.mode=?
        ORDER BY h.updated,h.rowid LIMIT 4""",
        (mode,),
    )
    progress = False
    for job in jobs:
        try:
            progress = store.step(job["run"]) or progress
        except (ValueError, KeyError, TypeError, HTTPException) as exc:
            block(job, str(exc))
    return progress


async def monitor(stop, mode):
    while not stop.is_set():
        try:
            if await owned_thread(process, mode):
                continue
        except Exception:
            log.exception("Forward desk unavailable")
        try:
            await asyncio.wait_for(stop.wait(), 0.5 if mode == "FORWARD" else 1)
        except TimeoutError:
            pass


async def supervise(stop):
    await asyncio.gather(monitor(stop, "FORWARD"), monitor(stop, "BACKTEST"))
