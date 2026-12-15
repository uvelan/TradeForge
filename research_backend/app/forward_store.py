"""Optimistic publication. Evaluation and source reads never hold the SQLite writer lock."""

import json
from hashlib import sha256
from time import time_ns
from uuid import uuid4

from fastapi import HTTPException

from . import db
from .analysis_evidence import canonical
from .forward_engine import (
    GAP,
    POLICY,
    TERMINAL,
    Request,
    fence_submissions,
    freshness,
    initial,
    performance,
    quote,
    transition,
)
from .lab_worker import notify
from .portfolio_risk import Session
from .portfolio_tape import bind
from .strategy_evidence import fingerprint


def now():
    return time_ns() // 1_000_000


def source(conn, key):
    row = conn.execute(
        """SELECT r.*,t.attempts,t.cursor_ms,t.until_ms,t.parent_id,t.last_error
                        FROM quote_recordings r JOIN tick_runs t ON r.id=t.recording_id
                        WHERE r.id=?""",
        (key,),
    ).fetchone()
    if not row or row["parent_id"] or not row["feed_id"]:
        raise ValueError("Select original tick history with a pinned feed")
    return dict(row)


def read(conn, key):
    row = conn.execute(
        """SELECT r.*,h.* FROM forward_runs r JOIN forward_heads h ON r.id=h.run
                        WHERE r.id=?""",
        (key,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Unknown forward account")
    spec, s = json.loads(row["spec"]), json.loads(row["state"])
    last = conn.execute(
        "SELECT revision,digest,chain FROM forward_steps WHERE run=? ORDER BY revision DESC LIMIT 1",
        (key,),
    ).fetchone()
    if (
        spec["policy"] != POLICY
        or row["root"] != fingerprint([key, spec])
        or row["recording"] != spec["request"]["recording"]
        or row["mode"] != spec["request"]["mode"]
        or row["status"] != s["status"]
        or fingerprint(s) != row["digest"]
        or (tuple(last) if last else (0, fingerprint(initial(spec)), row["root"]))
        != (row["revision"], row["digest"], row["chain"])
    ):
        raise ValueError("Forward checkpoint failed integrity check")
    return dict(row), spec, s


def anchor(conn, key, symbols, start):
    result = {}
    for symbol in symbols:
        row = conn.execute(
            """SELECT * FROM recorded_ticks WHERE recording_id=? AND symbol=? AND late=0
            AND market_utc_ms<? ORDER BY market_utc_ms DESC,ordinal DESC LIMIT 1""",
            (key, symbol, start),
        ).fetchone()
        if not row or start - row["market_utc_ms"] > GAP:
            raise ValueError("Waiting for a recent on-time quote for each symbol")
        result[symbol] = quote(row)
    return result


def baseline(conn, ref, config, feed, start):
    if not ref:
        return None
    row, spec, s = read(conn, ref)
    if (
        row["mode"] != "BACKTEST"
        or s["status"] != "COMPLETE"
        or not s["closed"]
        or s["manual"]
        or spec["feed"] != feed
        or spec["until"] > start
        or any(
            config[k] != spec["config"][k] for k in ("symbols", "limits", "versions")
        )
    ):
        raise ValueError(
            "Select an earlier completed backtest with trades, same feed, symbols, limits and versions"
        )
    return {"id": ref, "chain": row["chain"], "metrics": performance(s)}


def create(req: Request):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return create_locked(conn, req)


def create_locked(conn, req: Request):
    """The caller holds the writer lock, including when scheduled attachment wins."""
    live = req.mode == "FORWARD"
    prior = conn.execute(
        "SELECT id,spec FROM forward_runs WHERE request_id=?", (req.command_id,)
    ).fetchone()
    if prior:
        if json.loads(prior["spec"])["request"] != req.model_dump():
            raise ValueError("Creation ID already used")
        return {"id": prior["id"]}
    rec = source(conn, req.recording)
    symbols = json.loads(rec["symbols"])
    if not set(symbols) <= {"EURUSD", "GBPUSD"}:
        raise ValueError("Use only EURUSD and GBPUSD")
    if live:
        if conn.execute(
            "SELECT 1 FROM forward_runs WHERE mode='FORWARD' AND recording=?",
            (req.recording,),
        ).fetchone():
            raise ValueError("This recording already has a forward account")
        start = rec["cursor_ms"]
        if (
            rec["state"] != "RUNNING"
            or rec["last_error"]
            or not 0 <= now() - start <= GAP
        ):
            raise ValueError("Forward testing requires an active current feed")
        attempt = rec["attempts"]
    else:
        if rec["state"] != "COMPLETE" or not req.versions or req.benchmark:
            raise ValueError(
                "Backtest requires a completed recording and saved strategies"
            )
        # Seed from the first poll containing all instruments, without trading the seed.
        first = conn.execute(
            """SELECT attempt,until_ms FROM tick_windows WHERE recording_id=? AND
            status IN ('READ','RECOVERED') AND empty_symbols='[]' ORDER BY attempt LIMIT 1""",
            (req.recording,),
        ).fetchone()
        if not first:
            raise ValueError("Missing opening quotes")
        attempt, start = first
    seed = conn.execute(
        "SELECT committed_ms FROM tick_windows WHERE recording_id=? AND attempt=?",
        (req.recording, attempt),
    ).fetchone()
    if not seed:
        raise ValueError("Wait for the recorder to publish a window")
    through = conn.execute(
        "SELECT COALESCE(SUM(added),0) FROM tick_windows WHERE recording_id=? AND attempt<=?",
        (req.recording, attempt),
    ).fetchone()[0]
    if start >= rec["until_ms"] - GAP:
        raise ValueError("Leave at least 30 seconds for protective exits")
    quotes = anchor(conn, req.recording, symbols, start)
    if live and any(now() - q["ms"] > GAP for q in quotes.values()):
        raise ValueError("Stale opening quotes")
    cfg = Session(
        command_id=req.command_id,
        name=req.name,
        symbols=symbols,
        start_ms=start,
        end_ms=rec["until_ms"] - GAP,
        limits=req.limits,
        versions=req.versions,
    )
    spec = {
        "policy": POLICY,
        "request": req.model_dump(),
        "config": cfg.model_dump(),
        "versions": bind(conn, cfg, instrument_source="MT5_SAVED"),
        "benchmark": baseline(
            conn, req.benchmark, cfg.model_dump(), rec["feed_id"], start
        ),
        "feed": rec["feed_id"],
        "until": rec["until_ms"],
        "attempt": attempt,
        "through": through,
        "commit": seed[0],
        "anchors": quotes,
    }
    key = "FW-" + uuid4().hex
    root = fingerprint([key, spec])
    state = initial(spec)
    conn.execute(
        "INSERT INTO forward_runs VALUES(?,?,?,?,?,?,?)",
        (
            key,
            req.command_id,
            req.recording,
            req.mode,
            canonical(spec),
            root,
            db.utc_now(),
        ),
    )
    conn.execute(
        "INSERT INTO forward_heads VALUES(?,0,'RUNNING',?,?,?,?,NULL)",
        (key, canonical(state), fingerprint(state), root, now()),
    )
    return {"id": key}


def windows(conn, recording, state, count):
    result = []
    last = state["through"]
    rows = conn.execute(
        """SELECT * FROM tick_windows WHERE recording_id=? AND attempt>?
        ORDER BY attempt LIMIT ?""",
        (recording, state["attempt"], count),
    )
    for window in rows:
        ticks = [
            dict(t)
            for t in conn.execute(
                """SELECT * FROM recorded_ticks WHERE recording_id=?
              AND sequence>? AND sequence<=? ORDER BY sequence""",
                (recording, last, last + window["added"]),
            )
        ]
        last += len(ticks)
        result.append((dict(window), ticks))
        if last - state["through"] >= 10000:
            break
    return result


def tape_digest(data):
    """Hash exactly the v1 canonical JSON in bounded slices, including empty polls."""
    if sum(len(ticks) for _, ticks in data) <= 512:
        return fingerprint(data)
    digest = sha256(b"[")
    for index, (window, ticks) in enumerate(data):
        digest.update(b",[" if index else b"[")
        digest.update(canonical(window).encode())
        digest.update(b",[")
        for start in range(0, len(ticks), 512):
            if start:
                digest.update(b",")
            batch = json.dumps(
                ticks[start : start + 512],
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            digest.update(batch[1:-1].encode())
        digest.update(b"]]")
    digest.update(b"]")
    return digest.hexdigest()


def checksum(previous, rev, action, tape, state, events):
    digest = fingerprint(state)
    return digest, tape, fingerprint([previous, rev, action, tape, digest, events])


def publish(conn, row, state, action, events, tape=None):
    key, rev = row["id"], row["revision"] + 1
    digest, tape, chain = checksum(
        row["chain"], rev, action, tape or fingerprint([]), state, events
    )
    if not conn.execute(
        """UPDATE forward_heads SET revision=?,status=?,state=?,digest=?,chain=?,updated=?,error=NULL
                      WHERE run=? AND revision=? AND chain=?""",
        (
            rev,
            state["status"],
            canonical(state),
            digest,
            chain,
            now(),
            key,
            rev - 1,
            row["chain"],
        ),
    ).rowcount:
        return None
    request = action.get("command", {}).get("command_id")
    conn.execute(
        "INSERT INTO forward_steps VALUES(?,?,?,?,?,?,?)",
        (key, rev, request, canonical(action), tape, digest, chain),
    )
    for e in events:
        conn.execute(
            "INSERT INTO forward_events VALUES(?,?,?,?)",
            (key, e["seq"], rev, canonical(e)),
        )
        if e["kind"] in {
            "HALT",
            "CLOSE",
            "ENTRY",
            "UNPRICED",
            "DRIFT",
            "COMPLETE",
            "INTERRUPTED",
            "REJECT",
        }:
            notify(
                conn,
                "FORWARD",
                key,
                f"{row['mode']} · {e['kind']} {e.get('symbol', '')} {e.get('reason', '')} · {key[:11]}",
            )
    return {"revision": rev, "chain": chain}


ENTRY_BLOCK = "Entries blocked. Wait for a current, synchronized feed"


class WindowPending(ValueError):
    """An otherwise eligible account is one recorder commit behind its worker."""

    def __init__(self, attempt):
        super().__init__(ENTRY_BLOCK)
        self.attempt = attempt


def tradable(row, spec, state, rec, stamp):
    if (
        row["mode"] != "FORWARD"
        or row["error"]
        or rec["state"] != "RUNNING"
        or rec["last_error"]
        or rec["feed_id"] != spec["feed"]
        or not freshness(state, stamp)
        or not state["cursor"] <= stamp < state["end_ms"]
    ):
        raise ValueError(ENTRY_BLOCK)
    if rec["attempts"] == state["attempt"] + 1 and rec["cursor_ms"] <= stamp:
        raise WindowPending(rec["attempts"])
    if rec["attempts"] != state["attempt"]:
        raise ValueError(ENTRY_BLOCK)


def command(key, cmd):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        prior = conn.execute(
            "SELECT * FROM forward_steps WHERE run=? AND request_id=?",
            (key, cmd.command_id),
        ).fetchone()
        if prior:
            if json.loads(prior["instruction"])["command"] != cmd.model_dump():
                raise ValueError("Command ID conflict")
            return {"revision": prior["revision"], "chain": prior["chain"]}
        row, spec, s = read(conn, key)
        stamp = now()
        allowed = {
            "RUNNING": {"PAUSE", "ORDER", "CANCEL", "HALT", "EXIT", "TIGHTEN"},
            "PAUSED": {"RUN", "HALT", "EXIT", "TIGHTEN"},
        }
        if (
            cmd.action not in allowed.get(s["status"], set())
            or row["mode"] != "FORWARD"
        ):
            raise ValueError("Action unavailable")
        if cmd.action != "HALT" and cmd.revision != s["operator"]:
            raise ValueError("Another operator action committed. Refresh first")
        if cmd.action in ("ORDER", "RUN", "TIGHTEN"):
            tradable(row, spec, s, source(conn, row["recording"]), stamp)
        action = {"kind": "CONTROL", "stamp": stamp, "command": cmd.model_dump()}
        events = transition(key, spec, s, action, [])
        return publish(conn, row, s, action, events)


def plan(conn, row, spec, s):
    rec = source(conn, row["recording"])
    live = row["mode"] == "FORWARD"
    stamp = now() if live else 0
    if rec["feed_id"] != spec["feed"] or rec["until_ms"] != spec["until"]:
        raise ValueError("Pinned source changed")
    if live and (stamp < s["cursor"] or stamp - rec["heartbeat_ms"] > 45000):
        return {"kind": "END", "reason": "CLOCK_OR_LEASE"}, []
    if rec["attempts"] > s["attempt"]:
        data = windows(conn, row["recording"], s, 1 if live else 12)
        if not data:
            raise ValueError("Missing committed window")
        return {"kind": "WINDOW", "stamp": stamp, "count": len(data)}, data
    if rec["state"] != "RUNNING":
        return {"kind": "END", "reason": rec["state"]}, []
    if live and not s["halt"] and not freshness(s, stamp):
        return {"kind": "STOP", "reason": "STALE_FEED", "stamp": stamp}, []
    return None, []


def step(key):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        row, spec, s = read(conn, key)
        if s["status"] in TERMINAL or row["error"]:
            return False
        action, data = plan(conn, row, spec, s)
    if not action:
        return False
    events = transition(key, spec, s, action, data)
    tape = tape_digest(data)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if row["mode"] == "FORWARD" and any(e["kind"] == "SUBMIT" for e in events):
            action["published"] = max(action["stamp"], now())
            fence_submissions(s, events, action["published"])
        return bool(publish(conn, row, s, action, events, tape))


def audit(key):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        row, spec, actual = read(conn, key)
        return reconcile(conn, row, spec, actual)


def reconcile(conn, row, spec, actual, on_event=None, on_executable=None):
    """Replay a single read snapshot. Consumers only receive matched events."""
    key = row["id"]
    cfg = spec["config"]
    if (
        anchor(conn, row["recording"], cfg["symbols"], cfg["start_ms"])
        != spec["anchors"]
    ):
        raise ValueError("Opening evidence changed")
    state = initial(spec)
    chain = row["root"]
    event_rows = iter(
        conn.execute(
            "SELECT seq,revision,payload FROM forward_events WHERE run=? ORDER BY seq",
            (key,),
        )
    )
    count = 0
    for item in conn.execute(
        "SELECT * FROM forward_steps WHERE run=? ORDER BY revision", (key,)
    ):
        count += 1
        action = json.loads(item["instruction"])
        data = (
            windows(conn, row["recording"], state, action["count"])
            if action["kind"] == "WINDOW"
            else []
        )
        events = transition(key, spec, state, action, data, on_executable)
        digest, tape, chain = checksum(
            chain, count, action, tape_digest(data), state, events
        )
        if (digest, tape, chain, count) != (
            item["digest"],
            item["source_hash"],
            item["chain"],
            item["revision"],
        ):
            raise ValueError("Step reconciliation failed")
        for e in events:
            entry = next(event_rows, None)
            if not entry or tuple(entry) != (e["seq"], count, canonical(e)):
                raise ValueError("Ledger reconciliation failed")
            if on_event:
                on_event(e)
    if (
        next(event_rows, None)
        or actual != state
        or chain != row["chain"]
        or count != row["revision"]
    ):
        raise ValueError("Head reconciliation failed")
    return {
        "chain": chain,
        "revision": count,
        "events": state["sequence"],
        "cash": state["cash"],
    }
