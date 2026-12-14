"""Immutable command receipts, verified tape and optimistic portfolio checkpoints."""

import json
from time import time_ns
from uuid import uuid4

from fastapi import HTTPException

from . import db, domain
from .analysis_evidence import canonical
from .portfolio_engine import Engine, initialize
from .portfolio_risk import Command, Session, mark
from .portfolio_tape import VERSION, bind, pin, quotes
from .schemas import JournalInput
from .strategy_evidence import fingerprint


def create(config):
    payload = canonical(config.model_dump())
    with db.transaction() as conn:
        conn.execute("BEGIN")
        old = conn.execute("SELECT * FROM paper_sessions WHERE command_id=?", (config.command_id,)).fetchone()
        if old:
            return duplicate(old, payload)
        versions = bind(conn, config)
        manifest, blocks = pin(conn, config.symbols, config.start_ms, config.end_ms)
    key = "PF-" + uuid4().hex
    state = initialize(config, manifest, versions)
    root = fingerprint([key, config.model_dump(), manifest, versions])
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        old = conn.execute("SELECT * FROM paper_sessions WHERE command_id=?", (config.command_id,)).fetchone()
        if old:
            return duplicate(old, payload)
        conn.execute(
            "INSERT INTO paper_sessions VALUES(?,?,?,?,?,?,?)",
            (key, config.command_id, db.utc_now(), payload, canonical(manifest), canonical(versions), root),
        )
        conn.executemany(
            "INSERT INTO paper_blocks VALUES(?,?,?)",
            ((key, int(m), block) for m, (_, block) in blocks.items()),
        )
        conn.execute(
            "INSERT INTO paper_progress VALUES(?,0,'PAUSED',?,?,?,?,NULL)",
            (key, canonical(state), fingerprint(state), root, time_ns() // 1000),
        )
    return {"id": key}


def duplicate(row, payload):
    if row["config"] != payload:
        raise HTTPException(409, "Creation key already used with different settings")
    return {"id": row["id"]}


def read(conn, key):
    row = conn.execute(
        """SELECT * FROM paper_sessions s JOIN paper_progress p ON p.session=s.id
                       WHERE s.id=?""",
        (key,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Unknown paper session")
    state, manifest, config, versions = [
        json.loads(row[n]) for n in ("payload", "manifest", "config", "versions")
    ]
    if (
        row["root"] != fingerprint([key, config, manifest, versions])
        or fingerprint(state) != row["digest"]
        or row["status"] != state["status"]
        or state["tape"] != fingerprint(manifest)
    ):
        raise ValueError("Paper checkpoint or manifest mismatch")
    latest = conn.execute(
        "SELECT revision,chain,digest FROM paper_commands WHERE session=? ORDER BY revision DESC LIMIT 1",
        (key,),
    ).fetchone()
    if latest:
        if tuple(latest) != (row["revision"], row["chain"], row["digest"]):
            raise ValueError("Checkpoint has diverged from the latest immutable receipt")
    elif (
        row["revision"]
        or row["chain"] != row["root"]
        or state != initialize(Session.model_validate(config), manifest, versions)
    ):
        raise ValueError("Unrecognized initial checkpoint")
    return dict(row), state, manifest, config, versions


def snapshot(conn, key):
    row, state, manifest, config, versions = read(conn, key)
    public = {k: v for k, v in state.items() if k != "minutes"}
    return {
        "id": key,
        "name": config["name"],
        "revision": row["revision"],
        "chain": row["chain"],
        "policy": manifest["policy"],
        "error": row["error"],
        "book": mark(state),
        "state": public,
        "versions": [{k: v[k] for k in ("name", "version", "version_id", "fingerprint")} for v in versions],
    }


def apply(conn, key, state, manifest, versions, cmd):
    if manifest["policy"] != VERSION:
        raise ValueError("Unsupported paper replay policy")
    engine = Engine(key, state, versions)
    if cmd.action == "ADVANCE":
        right = min(state["cursor"] + cmd.seconds * 1000, state["last_ms"])
        engine.advance(quotes(conn, key, manifest, state["cursor"], right), right)
    else:
        engine.control(cmd)
    return engine.events


def receipt(conn, key, cmd):
    prior = conn.execute(
        "SELECT * FROM paper_commands WHERE session=? AND command_id=?", (key, cmd.command_id)
    ).fetchone()
    if prior:
        if prior["payload"] != canonical(cmd.model_dump()):
            raise HTTPException(409, "Command ID already used with a different payload")
        return {"revision": prior["revision"], "chain": prior["chain"]}


def journal(key, event):
    content = (
        f"Session {key} · {event['order_id']} · {event['reason']}\n"
        f"Net USD {event['net'] / 100:.2f} after simulated costs · UTC ms {event['ms']}\n"
        f"Paper only · {canonical(event['origin'])}"
    )
    return JournalInput(kind="R", title=f"Paper close · {event['symbol']}", content=content, tags=["paper"])


def compatible(conn, key, cmd, revision):
    # A button press may race replay steps, but may never cross another operator command.
    if cmd.revision == revision:
        return True
    if cmd.action not in ("PAUSE", "HALT") or cmd.revision > revision:
        return False
    return (
        conn.execute(
            """SELECT 1 FROM paper_commands WHERE session=? AND revision>? AND revision<=?
          AND command_id NOT GLOB 'worker_*' LIMIT 1""",
            (key, cmd.revision, revision),
        ).fetchone()
        is None
    )


def execute(key, cmd, *, worker=False):
    # A stop is a short control write. Quote replay never holds a writer lock.
    control = cmd.action in ("PAUSE", "HALT")
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE" if control else "BEGIN")
        old = receipt(conn, key, cmd)
        if old:
            return old
        row, state, manifest, _, versions = read(conn, key)
        allowed = {
            "PAUSED": {"ORDER", "CANCEL", "EXIT", "TIGHTEN", "RUN", "ADVANCE", "HALT"},
            "RUNNING": {"PAUSE", "HALT"},
            "LIQUIDATING": set(),
        }
        actions = (
            {"ADVANCE"}
            if worker and row["status"] in ("RUNNING", "LIQUIDATING")
            else allowed.get(row["status"], set())
        )
        if row["error"]:
            actions = {"RETRY", "HALT"} if not state["halt"] else {"RETRY"}
        if not compatible(conn, key, cmd, row["revision"]) or cmd.action not in actions:
            raise HTTPException(409, "Stale revision or unavailable action. Refresh the session.")
        events = apply(conn, key, state, manifest, versions, cmd)
        rev = row["revision"] + 1
        digest = fingerprint(state)
        chain = fingerprint([row["chain"], cmd.model_dump(), events, digest])
        if not control:
            conn.commit()
            conn.execute("BEGIN IMMEDIATE")
        old = receipt(conn, key, cmd)
        if old:
            return old
        changed = conn.execute(
            """UPDATE paper_progress SET revision=?,status=?,payload=?,digest=?,chain=?,updated=?,error=NULL
           WHERE session=? AND revision=? AND chain=? AND error IS ?""",
            (
                rev,
                state["status"],
                canonical(state),
                digest,
                chain,
                time_ns() // 1000,
                key,
                row["revision"],
                row["chain"],
                row["error"],
            ),
        )
        if not changed.rowcount:
            raise HTTPException(409, "Concurrent update. Refresh the session.")
        conn.execute(
            "INSERT INTO paper_commands VALUES(?,?,?,?,?,?)",
            (key, rev, cmd.command_id, canonical(cmd.model_dump()), chain, digest),
        )
        for event in events:
            note = domain.insert_journal(conn, journal(key, event))[0] if event["kind"] == "CLOSE" else None
            conn.execute(
                "INSERT INTO paper_events VALUES(?,?,?,?,?,?)",
                (key, event["seq"], rev, event["kind"], canonical(event), note),
            )
    if any(e["kind"] == "CLOSE" for e in events):
        domain.journal_materialize()
    return {"revision": rev, "chain": chain}


def audit(key):
    """Reconstruct the cash ledger, protective orders, rule decisions and final state from original BI5."""
    with db.transaction() as conn:
        conn.execute("BEGIN")
        row, current, manifest, raw, versions = read(conn, key)
        config = Session.model_validate(raw)
        verified, _ = pin(conn, config.symbols, config.start_ms, config.end_ms)
        if manifest != verified:
            raise ValueError("Original quote manifest changed")
        state = initialize(config, manifest, versions)
        chain = row["root"]
        seq = 0
        fills = 0
        for command in conn.execute("SELECT * FROM paper_commands WHERE session=? ORDER BY revision", (key,)):
            cmd = Command.model_validate_json(command["payload"])
            if (
                not compatible(conn, key, cmd, seq)
                or command["revision"] != seq + 1
                or command["command_id"] != cmd.command_id
            ):
                raise ValueError("Command sequence mismatch")
            seq += 1
            events = apply(conn, key, state, manifest, versions, cmd)
            for event in events:
                stored = conn.execute(
                    """SELECT e.*,j.content FROM paper_events e LEFT JOIN journal_entries j
                    ON e.journal_id=j.id WHERE e.session=? AND e.seq=?""",
                    (key, event["seq"]),
                ).fetchone()
                if (
                    not stored
                    or stored["revision"] != seq
                    or event != json.loads(stored["payload"])
                    or event["kind"] != stored["kind"]
                    or (event["kind"] == "CLOSE" and stored["content"] != journal(key, event).content)
                ):
                    raise ValueError("Paper event or journal mismatch")
                fills += int("fill_id" in event)
            chain = fingerprint([chain, cmd.model_dump(), events, fingerprint(state)])
            if chain != command["chain"] or command["digest"] != fingerprint(state):
                raise ValueError("Paper history mismatch")
        count = conn.execute("SELECT count(*) FROM paper_events WHERE session=?", (key,)).fetchone()[0]
        if (
            state != current
            or row["revision"] != seq
            or row["chain"] != chain
            or count != state["sequence"]
            or current["cash"] != config.limits.capital_cents + current["realized"] - current["fees"]
        ):
            raise ValueError("Portfolio reconciliation failed")
        return {
            "revision": seq,
            "fills": fills,
            "events": count,
            "chain": chain,
            "cash": state["cash"],
            "reconciled": True,
        }
