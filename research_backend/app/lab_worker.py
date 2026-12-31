"""Restartable local experiments. SQLite leases fence stale computations."""

import asyncio
import json
import logging
from time import monotonic, time_ns

from .worker_lifecycle import owned_thread
from . import db
from .analysis_evidence import canonical
from .lab_engine import Study, freeze, run_trial, tasks
from .lab_metrics import report
from .strategy_evidence import fingerprint

log = logging.getLogger(__name__)
LEASE = 120000


def now():
    return time_ns() // 1000000


def notify(conn, kind, key, message):
    conn.execute("INSERT INTO lab_notices(kind,reference,message) VALUES(?,?,?)", (kind, key, message[:320]))


def enqueue(conn, spec):
    key = "FX-" + fingerprint(spec)
    inserted = conn.execute(
        "INSERT OR IGNORE INTO lab_studies VALUES(?,?,?)", (key, canonical(spec), db.utc_now())
    )
    if inserted.rowcount:
        conn.execute(
            "INSERT INTO lab_jobs(study,revision,status,updated_ms) VALUES(?,0,'RUNNING',?)", (key, now())
        )
    return key


def checked(raw, digest):
    payload = json.loads(raw)
    if fingerprint(payload) != digest:
        raise ValueError("Research evidence checksum mismatch")
    return payload


def specification(conn, key):
    row = conn.execute("SELECT spec FROM lab_studies WHERE id=?", (key,)).fetchone()
    if not row or not key.startswith("FX-"):
        raise ValueError("Unknown research study")
    return checked(row[0], key[3:])


def results(conn, key):
    data = {}
    for i, c, raw, digest in conn.execute(
        "SELECT idx,candidate,payload,digest FROM lab_trials WHERE study=?", (key,)
    ):
        value = checked(raw, digest)
        if value["study"] != key or value["index"] != i or value["candidate"] != c:
            raise ValueError("Research trial identity mismatch")
        value["trial_hash"] = digest
        value.pop("actions")
        value.pop("decisions")
        data[i, c] = value
    return data


def claim():
    with db.transaction() as conn:
        # The conditional write also handles a competing API process.
        conn.execute("BEGIN IMMEDIATE")
        for _ in range(16):
            stamp = now()
            row = conn.execute(
                """SELECT study,revision FROM lab_jobs WHERE status='RUNNING'
                     AND (lease_ms IS NULL OR lease_ms<?) ORDER BY updated_ms,study LIMIT 1""",
                (stamp,),
            ).fetchone()
            if not row:
                return None
            key, rev = row
            if conn.execute(
                """UPDATE lab_jobs SET revision=revision+1,lease_ms=?,updated_ms=?
                    WHERE study=? AND revision=? AND status='RUNNING' AND (lease_ms IS NULL OR lease_ms<?)""",
                (stamp + LEASE, stamp, key, rev, stamp),
            ).rowcount:
                return key, rev + 1
        return None


class Superseded(Exception):
    pass


def work(key, revision):
    bound = (key, revision)
    last = monotonic()
    active = None

    def renew(lease_conn):
        try:
            if not lease_conn.execute(
                """UPDATE lab_jobs SET lease_ms=? WHERE study=? AND revision=?
                              AND status='RUNNING'""",
                (now() + LEASE, *bound),
            ).rowcount:
                raise Superseded()
            lease_conn.commit()
        except Superseded:
            lease_conn.rollback()
            raise

    def check():
        nonlocal last
        if monotonic() - last < 1:
            return
        last = monotonic()
        # Reuse the active connection (ending its read snapshot first) so workers
        # never hold two PostgreSQL pool connections across run_trial().
        if active is not None:
            if active.in_transaction:
                active.commit()
            renew(active)
        else:
            with db.transaction() as lease_conn:
                renew(lease_conn)

    with db.transaction() as conn:
        spec = specification(conn, key)
        done = results(conn, key)
    task = tasks(spec, done)
    trial = None
    if task:
        index, candidate = task
        with db.transaction() as conn:
            if not conn.execute(
                """UPDATE lab_jobs SET current_window=?,candidate=? WHERE study=?
                        AND revision=? AND status='RUNNING'""",
                (index, candidate, *bound),
            ).rowcount:
                return
        with db.transaction() as conn:
            active = conn
            try:
                trial = run_trial(conn, spec, index, candidate, check)
            finally:
                active = None
        trial.update(study=key, index=index, candidate=candidate)
        done[task] = {k: v for k, v in trial.items() if k not in ("actions", "decisions")} | {
            "trial_hash": fingerprint(trial)
        }
    final = None
    if not tasks(spec, done):
        final = report(spec, done)
        final["study"] = key
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute(
            """UPDATE lab_jobs SET status=?,revision=revision+1,lease_ms=NULL,
                updated_ms=?,current_window=NULL,candidate=NULL WHERE study=? AND revision=? AND status='RUNNING'""",
            ("COMPLETE" if final else "RUNNING", now(), *bound),
        ).rowcount:
            return
        if trial:
            conn.execute(
                "INSERT INTO lab_trials VALUES(?,?,?,?,?)",
                (key, index, candidate, canonical(trial), fingerprint(trial)),
            )
        if final:
            conn.execute("INSERT INTO lab_reports VALUES(?,?,?)", (key, canonical(final), fingerprint(final)))
            notify(conn, "STUDY", key, f"{spec['name']} completed · {final['metrics']['trades']} trades")


def step():
    job = claim()
    if not job:
        return False
    try:
        work(*job)
    except Superseded:
        pass
    except Exception as exc:
        log.exception("Research trial failed")
        reason = (
            str(exc)[:220]
            if isinstance(exc, ValueError)
            else "Trial interrupted. Inspect local logs and retry."
        )
        with db.transaction() as conn:
            if conn.execute(
                """UPDATE lab_jobs SET status='FAILED',revision=revision+1,lease_ms=NULL,error=?,updated_ms=?
                WHERE study=? AND revision=? AND status='RUNNING'""",
                (reason, now(), *job),
            ).rowcount:
                notify(conn, "STUDY", job[0], reason)
    return True


def watch(conn):
    row = conn.execute("SELECT * FROM lab_watches ORDER BY revision DESC LIMIT 1").fetchone()
    return dict(row, config=json.loads(row["config"])) if row else {"revision": 0, "config": None}


def schedule_cutoff(daily, stamp):
    if not daily:
        return stamp
    hour, minute = map(int, daily.split(":"))
    today = stamp // 86400000 * 86400000 + (hour * 60 + minute) * 60000
    return today if today <= stamp else today - 86400000


def discover():
    """Evaluate each newly completed matching replay once. Never start a feed or modify the replay."""
    with db.transaction() as conn:
        cfg = watch(conn)
        recipe = cfg["config"]
        if not recipe:
            return
        rowid = "_tf_rowid" if getattr(conn, "pg", None) is not None else "rowid"
        row = conn.execute(
            f"""SELECT s.id FROM paper_sessions s JOIN paper_progress p ON s.id=p.session
            WHERE s.{rowid}>? AND p.status='COMPLETE' AND p.updated<=? AND NOT EXISTS
            (SELECT 1 FROM lab_occurrences o WHERE o.revision=? AND o.session=s.id)
            ORDER BY s.{rowid} LIMIT 1""",
            (cfg["after_session"], schedule_cutoff(cfg["daily_utc"], now()) * 1000 + 999, cfg["revision"]),
        ).fetchone()
        if not row:
            return
        session = row[0]
        try:
            spec = freeze(conn, Study(**recipe, sessions=[session]))
            error = None
        except ValueError as exc:
            error = str(exc)[:200]
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if (
            watch(conn)["revision"] != cfg["revision"]
            or conn.execute(
                "SELECT 1 FROM lab_occurrences WHERE revision=? AND session=?", (cfg["revision"], session)
            ).fetchone()
        ):
            return
        key = None if error else enqueue(conn, spec)
        conn.execute("INSERT INTO lab_occurrences VALUES(?,?,?,?)", (cfg["revision"], session, key, error))
        if error:
            notify(conn, "SKIPPED", session, error)


async def supervise(stop):
    next_scan = 0
    while not stop.is_set():
        try:
            if monotonic() >= next_scan:
                await owned_thread(discover)
                next_scan = monotonic() + 3
            if await owned_thread(step):
                continue
        except Exception:
            log.exception("Research worker unavailable")
        try:
            await asyncio.wait_for(stop.wait(), 1)
        except TimeoutError:
            pass
