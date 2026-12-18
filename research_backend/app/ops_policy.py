"""Local opt-ins are scoped to a specific database location and future recorder starts."""

import json
from hashlib import sha256
from pathlib import Path

from fastapi import HTTPException
from pydantic import Field

from . import db, forward_store
from . import quote_recording as recorder
from .forward_engine import GAP, Request, freshness
from .lab_worker import notify
from .portfolio_risk import Contract
from .recording_lease import expire

BACKOFF_MS = (5_000, 15_000, 45_000)
MAX_CATCHUP_MS = 600_000


class Settings(Contract):
    revision: int = Field(ge=0, le=2**63 - 2)
    recovery: bool
    backup_utc: str | None = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    template: str | None = Field(pattern=r"^FW-[a-f0-9]{32}$")


def identity():
    return sha256(str(Path(db.DATABASE).resolve()).encode()).hexdigest()


def policy(conn):
    row = conn.execute(
        "SELECT * FROM ops_policies ORDER BY revision DESC LIMIT 1"
    ).fetchone()
    if not row or row["profile"] != identity():
        return {
            "revision": row["revision"] if row else 0,
            "recovery": False,
            "backup_utc": None,
            "template": None,
            "relocated": bool(row),
            "saved_ms": None,
        }
    return {
        "revision": row["revision"],
        "recovery": bool(row["recovery"]),
        "backup_utc": row["backup_utc"],
        "template": row["template"],
        "relocated": False,
        "saved_ms": row["saved_ms"],
    }


def template_spec(conn, key):
    row, spec, s = forward_store.read(conn, key)
    if (
        row["mode"] != "BACKTEST"
        or row["error"]
        or s["status"] != "COMPLETE"
        or not s["closed"]
        or s["manual"]
        or not spec["versions"]
    ):
        raise ValueError(
            "Choose a completed automated tick backtest with a closed trade"
        )
    return spec


def update(settings):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if policy(conn)["revision"] != settings.revision:
            raise HTTPException(
                409, "Operations settings changed. Reload before saving."
            )
        if settings.template:
            template_spec(conn, settings.template)
        conn.execute(
            "INSERT INTO ops_policies VALUES(?,?,?,?,?,?)",
            (
                settings.revision + 1,
                identity(),
                recorder.now_ms(),
                settings.recovery,
                settings.backup_utc,
                settings.template,
            ),
        )
        return policy(conn)


def bind_capture(conn, key):
    cfg = policy(conn)
    if cfg["recovery"] or cfg["template"]:
        conn.execute("INSERT INTO ops_captures VALUES(?,?,0)", (key, cfg["revision"]))


def claim_recovery():
    """Single writer arbitrates manual recovery, competing workers, stop and settings edits."""
    from .job_ownership import legacy
    with db.transaction() as conn:
        if not policy(conn)["recovery"]:
            return None
        conn.execute("BEGIN IMMEDIATE")
        cfg = policy(conn)
        if not cfg["recovery"] or not legacy(conn, "RECOVERY", "FX"):
            return None
        now = recorder.now_ms()
        expire(conn, now)
        if conn.execute(
            "SELECT 1 FROM quote_recordings WHERE state='RUNNING'"
        ).fetchone():
            return None
        # A newer manual start supersedes any previous reconnect request.
        r = conn.execute(
            """SELECT r.*,t.cursor_ms,t.until_ms,o.depth FROM quote_recordings r
            JOIN tick_runs t ON t.recording_id=r.id JOIN ops_captures o ON o.recording=r.id
            WHERE r.rowid=(SELECT max(rowid) FROM quote_recordings)
            AND o.revision=? AND o.depth<? AND r.feed_id IS NOT NULL
            AND ((r.state='FAILED' AND r.reason IN ('SOURCE_UNAVAILABLE','SOURCE_TIMEOUT'))
              OR (r.state='INTERRUPTED' AND r.reason='LEASE_EXPIRED'))
            AND t.cursor_ms<t.until_ms AND t.cursor_ms<?
            AND NOT EXISTS(SELECT 1 FROM tick_runs WHERE parent_id=r.id)""",
            (cfg["revision"], len(BACKOFF_MS), now),
        ).fetchone()
        if not r or not BACKOFF_MS[r["depth"]] <= now - r["ended_ms"] <= MAX_CATCHUP_MS:
            return None
        config = recorder.RecordingConfig(
            mode="TICKS",
            symbols=json.loads(r["symbols"]),
            interval_seconds=r["interval_seconds"],
        )
        key = recorder.claim_locked(conn, config, r["id"], now)
        # A manual recovery only reads the missing prefix up to now. Automatic recovery
        # continues to the original deadline. The parent and its evidence stay sealed.
        conn.execute(
            "UPDATE tick_runs SET until_ms=? WHERE recording_id=?", (r["until_ms"], key)
        )
        conn.execute(
            "UPDATE quote_recordings SET deadline_ms=? WHERE id=?", (r["until_ms"], key)
        )
        conn.execute(
            "INSERT INTO ops_captures VALUES(?,?,?)",
            (key, cfg["revision"], r["depth"] + 1),
        )
        notify(
            conn,
            "OPERATIONS",
            key,
            f"Tick recovery {r['depth'] + 1}/3 · {r['id'][:8]} → {key[:8]}",
        )
        return key, config


def attach():
    """Start a fresh paper account only on the first usable poll of a scheduled original."""
    from .job_ownership import legacy
    with db.transaction() as conn:
        if not policy(conn)["template"]:
            return
        conn.execute("BEGIN IMMEDIATE")
        cfg = policy(conn)
        if not cfg["template"] or not legacy(conn, "PAPER_START", "FX"):
            return
        row = conn.execute(
            """SELECT r.*,t.cursor_ms,t.last_error FROM quote_recordings r
            JOIN tick_runs t ON t.recording_id=r.id JOIN ops_captures o ON o.recording=r.id
            WHERE r.state='RUNNING' AND o.revision=? AND t.parent_id IS NULL
            AND EXISTS(SELECT 1 FROM recording_occurrences WHERE recording_id=r.id AND status='STARTED')
            AND NOT EXISTS(SELECT 1 FROM ops_starts WHERE recording=r.id)""",
            (cfg["revision"],),
        ).fetchone()
        if not row:
            return
        key = row["id"]
        stamp = recorder.now_ms()
        run = reason = None
        try:
            if not 0 <= stamp - row["started_ms"] <= 90_000:
                raise ValueError("No fresh opening poll within 90 seconds")
            if not row["feed_id"] or row["last_error"]:
                return
            spec = template_spec(conn, cfg["template"])
            if spec["feed"] != row["feed_id"] or spec["config"][
                "symbols"
            ] != json.loads(row["symbols"]):
                raise ValueError(
                    "Feed or instruments differ from the selected backtest"
                )
            if not 0 <= stamp - row["cursor_ms"] <= GAP:
                return
            try:
                anchors = forward_store.anchor(
                    conn, key, spec["config"]["symbols"], row["cursor_ms"]
                )
            except ValueError:
                return
            if not freshness({"quotes": anchors}, stamp):
                return
            request = Request.model_validate(
                {
                    **spec["request"],
                    "mode": "FORWARD",
                    "name": "Scheduled · " + key[:8],
                    "command_id": "scheduled_" + key,
                    "recording": key,
                    "benchmark": cfg["template"],
                }
            )
            run = forward_store.create_locked(conn, request)["id"]
        except (ValueError, HTTPException) as exc:
            reason = str(exc)[:180]
        conn.execute(
            "INSERT INTO ops_starts VALUES(?,?,?,?)", (key, run, reason, stamp)
        )
        notify(
            conn,
            "OPERATIONS",
            key,
            "Scheduled paper account " + run
            if run
            else "Paper start skipped · " + reason,
        )
