"""Versioned recording watches, historical scans and append-only alert reviews."""

import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import db, quote_recording as rec
from .recording_lease import snapshot
from .recording_watch import Rule

router = APIRouter(prefix="/api/market/engine/watch")
Status = Literal["NEW", "REVIEWED", "DISMISSED"]
MAX_ID = 2**63 - 1
Key = Annotated[int, Path(ge=1, le=MAX_ID)]


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    revision: int = Field(ge=0, lt=MAX_ID)


class Watch(Revision):
    enabled: bool
    rules: list[Rule] = Field(max_length=12)

    @model_validator(mode="after")
    def distinct(self):
        if self.enabled and not self.rules:
            raise ValueError("Add a rule before enabling monitoring")
        if len({r.name.casefold() for r in self.rules}) != len(self.rules):
            raise ValueError("Use distinct rule names")
        if len({r.model_dump_json(exclude={"name"}) for r in self.rules}) != len(self.rules):
            raise ValueError("Duplicate rule conditions")
        return self


class Review(Revision):
    status: Status
    note: str = Field(default="", max_length=1000)


def _config(row):
    if not row:
        return dict(revision=0, enabled=False, rules=[])
    return dict(revision=row["revision"], enabled=bool(row["enabled"]), rules=json.loads(row["rules"]))


@router.get("/settings")
def settings():
    return _config(db.one("SELECT * FROM recording_watches ORDER BY revision DESC LIMIT 1"))


@router.post("/settings")
def save(update: Watch):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM recording_watches ORDER BY revision DESC LIMIT 1").fetchone()
        current = _config(row)
        if current["revision"] != update.revision:
            raise HTTPException(409, "Rules changed. Reload before saving.")
        if update.model_dump() == current:
            return current
        result = update.model_dump()
        result["revision"] += 1
        conn.execute("INSERT INTO recording_watches VALUES(?,?,?,?)",
                     (result["revision"], update.enabled, json.dumps(result["rules"]), rec.now_ms()))
        return result


@router.post("/scan/{key}")
def scan(key: str, request: Revision):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        info = rec.read_detail(conn, key)
        if "ticks" not in info or info["state"] == "RUNNING":
            raise HTTPException(409, "Choose a finished tick recording")
        watch = _config(conn.execute("SELECT * FROM recording_watches ORDER BY revision DESC LIMIT 1").fetchone())
        if watch["revision"] != request.revision:
            raise HTTPException(409, "Rules changed. Reload before scanning.")
        if not any(r["symbol"] in ["*", *info["symbols"]] for r in watch["rules"]):
            raise HTTPException(409, "Save a rule matching this recording first")
        conn.execute("""INSERT INTO recording_watch_runs(recording_id,revision,origin,processed_ms,state)
            VALUES(?,?,'SCAN',?,'PENDING') ON CONFLICT(recording_id,revision) DO NOTHING""",
            (key, request.revision, info["ticks"]["from_ms"]))
        row = conn.execute("SELECT * FROM recording_watch_runs WHERE recording_id=? AND revision=?",
                           (key, request.revision)).fetchone()
        return dict(row)


@router.post("/runs/{run_id}/retry")
def retry(run_id: Key):
    with db.transaction() as conn:
        if not conn.execute("UPDATE recording_watch_runs SET state='PENDING' WHERE id=? AND state='ERROR'",
                            (run_id,)).rowcount:
            raise HTTPException(409, "Only failed scans can be retried")
    return {"state": "PENDING"}


_JOIN = """FROM recording_alerts a JOIN recording_watch_runs w ON a.run_id=w.id
    JOIN quote_recordings r ON r.id=w.recording_id
    JOIN recording_watches v ON v.revision=w.revision
    LEFT JOIN recording_alert_reviews z ON z.alert_id=a.id AND z.revision=(
        SELECT MAX(revision) FROM recording_alert_reviews WHERE alert_id=a.id)"""
_COLUMNS = """a.*,w.recording_id,w.revision,w.origin,r.feed_id,v.rules,
    COALESCE(z.status,'NEW') AS status,COALESCE(z.revision,0) AS review_revision,
    COALESCE(z.note,'') AS note,z.reviewed_ms"""


def _alert(row):
    item = dict(row)
    item["rule"] = json.loads(item.pop("rules"))[item["rule_index"]]
    item["evidence"] = json.loads(item["evidence"])
    return item


@router.get("/inbox")
def inbox(before: int | None = Query(None, ge=1, le=MAX_ID), status: Status | None = None,
          origin: Literal["CAPTURE", "SCAN"] | None = None, symbol: str | None = Query(None, max_length=32),
          recording: str | None = Query(None, max_length=64),
          run_id: int | None = Query(None, ge=1, le=MAX_ID)):
    # Scope progress and alerts together. Alert-only filters must not hide a zero-match run.
    scope = [(column, value) for column, value in (("w.recording_id=?", recording), ("w.id=?", run_id))
             if value is not None]
    conditions = [column for column, _ in scope]
    args = [value for _, value in scope]
    run_where = " WHERE " + " AND ".join(conditions) if conditions else ""
    run_args = tuple(args)
    for condition, value in (("a.id<?", before), ("COALESCE(z.status,'NEW')=?", status),
                             ("w.origin=?", origin), ("a.symbol=?", symbol)):
        if value is not None:
            conditions.append(condition)
            args.append(value)
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    with snapshot(rec.now_ms) as conn:
        items = conn.execute(f"SELECT {_COLUMNS} {_JOIN} {where} ORDER BY a.id DESC LIMIT 26", args).fetchall()
        runs = conn.execute("""SELECT w.*,r.state AS recording_state,r.symbols,r.started_ms,
            (SELECT COUNT(*) FROM recording_alerts a WHERE a.run_id=w.id) AS matches
            FROM recording_watch_runs w JOIN quote_recordings r ON r.id=w.recording_id """
            + run_where + " ORDER BY w.id DESC LIMIT 8", run_args).fetchall()
        return dict(items=[_alert(r) for r in items[:25]], next_cursor=items[24]["id"] if len(items) > 25 else None,
                    runs=[dict(dict(r), symbols=json.loads(r["symbols"])) for r in runs])


@router.get("/alerts/{alert_id}")
def detail(alert_id: Key, response: Response):
    with snapshot(rec.now_ms) as conn:
        row = conn.execute(f"SELECT {_COLUMNS} {_JOIN} WHERE a.id=?", (alert_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown recording alert")
        reviews = conn.execute("SELECT * FROM recording_alert_reviews WHERE alert_id=? ORDER BY revision",
                               (row["id"],))
        response.headers["Content-Disposition"] = f'attachment; filename="recording-alert-{row["id"]}.json"'
        return dict(format="tradeforge.recording-alert.v1", coverage_verified=False,
                    alert=_alert(row), reviews=[dict(r) for r in reviews])


@router.post("/alerts/{alert_id}/review")
def review(alert_id: Key, update: Review):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM recording_alerts WHERE id=?", (alert_id,)).fetchone():
            raise HTTPException(404, "Unknown recording alert")
        row = conn.execute("SELECT * FROM recording_alert_reviews WHERE alert_id=? ORDER BY revision DESC LIMIT 1",
                           (alert_id,)).fetchone()
        if (row["revision"] if row else 0) != update.revision:
            raise HTTPException(409, "Review changed. Reload the inbox before saving.")
        conn.execute("INSERT INTO recording_alert_reviews VALUES(?,?,?,?,?)",
                     (alert_id, update.revision + 1, update.status, update.note, rec.now_ms()))
    return {"revision": update.revision + 1}
