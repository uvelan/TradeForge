"""Local research campaigns, trade reviews and opt-in replay monitoring."""

import json
import zlib
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from shutil import disk_usage
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from . import db, domain
from . import lab_worker as worker
from .analysis_evidence import canonical
from .lab_engine import Recipe, Study, freeze, library
from .lab_metrics import neighbors
from .portfolio_risk import Contract
from .schemas import JournalInput, Tag
from .strategy_evidence import fingerprint
from .strategy_routes import validated

router = APIRouter(prefix="/api/forex-lab")


class Control(Contract):
    action: Literal["PAUSE", "RESUME", "CANCEL", "RETRY"]
    revision: int = Field(ge=0, le=2**31 - 1)


class Watch(Contract):
    revision: int = Field(ge=0, le=2**31 - 1)
    config: Recipe | None
    daily_utc: str | None = Field(None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")


class Lesson(Contract):
    revision: int = Field(ge=0, le=2**31 - 1)
    digest: str = Field(pattern="^[a-f0-9]{64}$")
    subject: str = Field(default="STUDY", max_length=100)
    disposition: Literal["KEEP_TESTING", "REVISE", "REJECT"]
    note: str = Field(min_length=5, max_length=3000)
    tags: list[Tag] = Field(default_factory=list, max_length=8)


@contextmanager
def checked():
    try:
        yield
    except (ValueError, OSError, zlib.error) as exc:
        raise HTTPException(409, str(exc)[:300]) from exc


@router.get("/library")
def templates():
    return [validated(d)["definition"] for d in library()]


@router.get("/windows")
def windows(before: int = Query(2**63 - 1, ge=1, le=2**63 - 1)):
    return db.rows(
        """SELECT s.id,s.rowid AS cursor,json_extract(config,'$.name') AS name,
        json_extract(config,'$.start_ms') AS start_ms,json_extract(config,'$.end_ms') AS end_ms,
        json_extract(config,'$.symbols') AS symbols,json_extract(config,'$.limits.trade_bps') AS risk,
        json_extract(config,'$.limits.capital_cents') AS capital,p.status
        FROM paper_sessions s JOIN paper_progress p ON p.session=s.id
        WHERE p.status IN ('COMPLETE','HALTED') AND s.rowid<? ORDER BY s.rowid DESC LIMIT 100""",
        (before,),
    )


@router.post("/studies")
def submit(request: Study):
    with checked(), db.transaction() as conn:
        conn.execute("BEGIN")
        spec = freeze(conn, request)
    with db.transaction() as conn:
        return {"id": worker.enqueue(conn, spec)}


@router.get("/studies")
def studies(before: int = Query(2**63 - 1, ge=1, le=2**63 - 1)):
    return db.rows(
        """SELECT s.id,s.rowid AS cursor,json_extract(spec,'$.name') AS name,created_at,status
            FROM lab_studies s JOIN lab_jobs j ON j.study=s.id WHERE s.rowid<? ORDER BY s.rowid DESC LIMIT 50""",
        (before,),
    )


def published(conn, key):
    row = conn.execute("SELECT payload,digest FROM lab_reports WHERE study=?", (key,)).fetchone()
    if not row:
        raise HTTPException(409, "Study has no published report")
    result = worker.checked(*row)
    if result["study"] != key:
        raise ValueError("Study mismatch")
    return result, row["digest"]


def reviews(conn, key):
    items = []
    counts = Counter()
    seen = set()
    for row in conn.execute("SELECT * FROM lab_lessons WHERE study=? ORDER BY revision DESC,subject", (key,)):
        data = json.loads(row["payload"])
        if row["subject"] not in seen:
            counts.update(set(data["tags"]))
            seen.add(row["subject"])
        items.append(dict(data, revision=row["revision"], journal_id=row["journal_id"]))
    return {"items": items, "repeated": {k: n for k, n in counts.items() if n >= 2}}


@router.get("/studies/{key}")
def detail(key: str):
    with checked(), db.transaction() as conn:
        conn.execute("BEGIN")
        spec = worker.specification(conn, key)
        job = dict(conn.execute("SELECT * FROM lab_jobs WHERE study=?", (key,)).fetchone())
        job["finished"] = conn.execute("SELECT count(*) FROM lab_trials WHERE study=?", (key,)).fetchone()[0]
        result = digest = None
        if job["status"] == "COMPLETE":
            result, digest = published(conn, key)
        return {"job": job, "spec": spec, "report": result, "digest": digest, "reviews": reviews(conn, key)}


@router.get("/studies/{key}/trials/{index}/{candidate}")
def trial(key: str, index: int, candidate: str):
    with checked(), db.transaction() as conn:
        result, _ = published(conn, key)
        proof = next(
            (t["proof"] for t in result["trials"] if t["index"] == index and t["key"] == candidate), None
        )
        if not proof:
            raise HTTPException(404, "Unknown trial")
        row = conn.execute(
            "SELECT payload,digest FROM lab_trials WHERE study=? AND idx=? AND candidate=?",
            (key, index, candidate),
        ).fetchone()
        if not row or row["digest"] != proof:
            raise ValueError("Published trial mismatch")
        return worker.checked(*row)


@router.post("/studies/{key}/control")
def control(key: str, request: Control):
    allowed, status = {
        "PAUSE": (("RUNNING",), "PAUSED"),
        "RESUME": (("PAUSED",), "RUNNING"),
        "CANCEL": (("PAUSED", "RUNNING", "FAILED"), "CANCELLED"),
        "RETRY": (("FAILED",), "RUNNING"),
    }[request.action]
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        job = conn.execute("SELECT * FROM lab_jobs WHERE study=?", (key,)).fetchone()
        if not job or job["status"] not in allowed or job["revision"] != request.revision:
            raise HTTPException(409, "Study changed. Refresh before issuing a command.")
        conn.execute(
            """UPDATE lab_jobs SET status=?,revision=revision+1,error=NULL,updated_ms=?,current_window=NULL,
                    candidate=NULL,lease_ms=NULL WHERE study=?""",
            (status, worker.now(), key),
        )
    return {"status": status}


@router.post("/studies/{key}/lessons")
def lesson(key: str, request: Lesson):
    with checked(), db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        result, digest = published(conn, key)
        if digest != request.digest or request.subject not in {"STUDY", *(t["id"] for t in result["trades"])}:
            raise ValueError("Review subject or report changed")
        last = conn.execute(
            "SELECT * FROM lab_lessons WHERE study=? AND subject=? ORDER BY revision DESC LIMIT 1",
            (key, request.subject),
        ).fetchone()
        payload = canonical(request.model_dump())
        if last and last["payload"] == payload:
            note = last["journal_id"]
        else:
            if request.revision != (last["revision"] if last else 0):
                raise ValueError("A newer lesson exists. Refresh before revising.")
            entry = JournalInput(
                kind="R",
                title=f"Forex research · {request.disposition} · {key[3:13]}",
                content=f"{request.note}\nResearch {key} · {request.subject} · report {digest}",
                tags=sorted({"research", *request.tags}),
            )
            note = domain.insert_journal(conn, entry)[0]
            conn.execute(
                "INSERT INTO lab_lessons VALUES(?,?,?,?,?)",
                (key, request.subject, request.revision + 1, note, payload),
            )
    domain.journal_materialize()
    return {"journal_id": note}


class Probe(Contract):
    strategy: str = Field(pattern=r"^SV-[a-f0-9]{32}$")
    symbol: Literal["EURUSD", "GBPUSD"]
    side: Literal["BUY", "SELL"]
    opened: int = Field(ge=0, le=32503680000000)
    spread: int = Field(ge=0, le=100000)
    stop_points: int = Field(gt=0, le=100000)
    target_points: int = Field(gt=0, le=1000000)


@router.post("/studies/{key}/similar")
def similar(key: str, request: Probe):
    with checked(), db.transaction() as conn:
        data, _ = published(conn, key)
        if data["scope"] != "WALK_FORWARD":
            raise ValueError("Historical comparison requires walk-forward evidence")
        return neighbors(data["trades"], request.model_dump())


@router.get("/watch")
def settings():
    with db.transaction() as conn:
        return worker.watch(conn)


@router.post("/watch")
def save_watch(request: Watch):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if worker.watch(conn)["revision"] != request.revision:
            raise HTTPException(409, "Watch changed. Refresh first.")
        if request.config:
            for v in request.config.versions:
                if not conn.execute(
                    "SELECT 1 FROM strategy_versions WHERE version_id=? AND status='READY_FOR_EVALUATION'",
                    (v,),
                ).fetchone():
                    raise HTTPException(409, "Unknown strategy version")
        cursor = conn.execute("SELECT coalesce(max(rowid),0) FROM paper_sessions").fetchone()[0]
        conn.execute(
            "INSERT INTO lab_watches VALUES(?,?,?,?,?)",
            (
                request.revision + 1,
                canonical(request.config.model_dump() if request.config else None),
                cursor,
                db.utc_now(),
                request.daily_utc if request.config else None,
            ),
        )
        return worker.watch(conn)


@router.get("/notices")
def inbox(before: int = Query(2**63 - 1, ge=1, le=2**63 - 1), unread: bool = False):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        rows = conn.execute(
            """SELECT n.*,a.acknowledged FROM lab_notices n LEFT JOIN lab_ack a USING(id)
            WHERE id<? AND (?=0 OR acknowledged IS NULL) ORDER BY id DESC LIMIT 40""",
            (before, unread),
        )
        count = conn.execute(
            "SELECT (SELECT COUNT(*) FROM lab_notices)-(SELECT COUNT(*) FROM lab_ack)"
        ).fetchone()[0]
        return {"items": list(map(dict, rows)), "unread": count}


@router.post("/notices/{number}/ack")
def acknowledge(number: int):
    with db.transaction() as conn:
        if (
            not 0 < number < 2**63
            or not conn.execute("SELECT 1 FROM lab_notices WHERE id=?", (number,)).fetchone()
        ):
            raise HTTPException(404, "Notice unavailable")
        conn.execute("INSERT OR IGNORE INTO lab_ack VALUES(?,?)", (number, db.utc_now()))
    return {"id": number}


@router.get("/health")
def health():
    with db.transaction() as conn:
        counts = conn.execute("SELECT status,count(*) AS n FROM lab_jobs GROUP BY status")
        return {
            "studies": dict(counts),
            "free_bytes": disk_usage(Path(db.DATABASE).parent).free,
            "paper_errors": conn.execute(
                "SELECT count(*) FROM paper_progress WHERE error IS NOT NULL"
            ).fetchone()[0],
            "expired_leases": conn.execute(
                "SELECT count(*) FROM lab_jobs WHERE lease_ms<?", (worker.now(),)
            ).fetchone()[0],
            "checks": conn.execute("PRAGMA quick_check(1)").fetchone()[0],
            "foreign_key_error": bool(conn.execute("PRAGMA foreign_key_check").fetchone()),
        }


@router.post("/studies/{key}/verify")
def reproduce(key: str):
    """Rebuild all trial hashes and the summary from the original verified BI5 windows."""
    from .lab_engine import run_trial, tasks
    from .lab_metrics import report
    from .portfolio_tape import pin

    with checked(), db.transaction() as conn:
        spec = worker.specification(conn, key)
        expected, digest = published(conn, key)
        trials = worker.results(conn, key)
        for w in spec["windows"]:
            manifest, _ = pin(conn, w["symbols"], w["start_ms"], w["end_ms"])
            if fingerprint(manifest) != w["tape"]:
                raise ValueError("Window differs from pinned BI5 inputs")
        rebuilt = {}
        while task := tasks(spec, rebuilt):
            i, c = task
            data = run_trial(conn, spec, i, c, lambda: None)
            data.update(study=key, index=i, candidate=c)
            proof = fingerprint(data)
            if task not in trials or trials[task]["trial_hash"] != proof:
                raise ValueError(f"Trial {i + 1}/{c} differs from its receipt")
            rebuilt[task] = trials[task]
        if len(rebuilt) != len(trials) or {**report(spec, rebuilt), "study": key} != expected:
            raise ValueError("Research report mismatch")
        return {"verified": True, "digest": digest, "trials": len(trials)}
