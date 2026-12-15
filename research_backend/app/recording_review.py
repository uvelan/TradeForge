"""Recorder diagnostics and frozen six-candle decision exercises."""

import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from . import db, domain
from . import recording_engine as engine
from .portfolio_risk import Contract
from .schemas import JournalInput
from .strategy_evidence import fingerprint
from .tick_history import OVERLAP_MS

router = APIRouter(prefix="/api/market/engine/sessions")


def session(conn, key):
    row = conn.execute(
        """SELECT r.id,r.state,r.feed_id,r.symbols,r.samples,r.reason,t.from_ms,t.cursor_ms,
            t.attempts,t.duplicates,t.recovered_windows,t.until_ms FROM quote_recordings r
            JOIN tick_runs t ON r.id=t.recording_id WHERE r.id=?""",
        (key,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Tick recording unavailable")
    return row


@router.get("/{key}/quality")
def quality(key: str):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        row = session(conn, key)
        counts = conn.execute(
            """SELECT count(*),COALESCE(sum(added),0),
            count(*) FILTER (WHERE status NOT IN ('READ','RECOVERED')),
            count(*) FILTER (WHERE status='RECOVERED'),COALESCE(sum(duplicates),0)
            FROM tick_windows WHERE recording_id=?""",
            (key,),
        ).fetchone()
        expected = (
            row["attempts"],
            row["samples"],
            row["recovered_windows"],
            row["duplicates"],
        )
        if (counts[0], counts[1], counts[3], counts[4]) != expected:
            raise HTTPException(409, "Recorder window counters disagree")
        lanes = []
        for symbol in json.loads(row["symbols"]):
            summary = conn.execute(
                """WITH stream AS (
              SELECT market_utc_ms AS stamp, received_utc_ms-market_utc_ms AS delay, late,
              market_utc_ms-lag(market_utc_ms) OVER(ORDER BY market_utc_ms,ordinal) AS gap
              FROM recorded_ticks WHERE recording_id=? AND symbol=?)
              SELECT count(*),min(stamp),max(stamp),max(gap),max(delay),
              count(*) FILTER (WHERE delay<0),count(*) FILTER (WHERE gap>30000),
              count(*) FILTER (WHERE late=1) FROM stream""",
                (key, symbol),
            ).fetchone()
            n, first, last, gap, delay, clock, pauses, late = summary
            leading = first - row["from_ms"] if n else None
            trailing = row["cursor_ms"] - last if n else None
            lanes.append(
                {
                    "symbol": symbol,
                    "ticks": n,
                    "late": late,
                    "worst_delay_ms": delay,
                    "clock_errors": clock,
                    "gaps_over_30s": pauses,
                    "longest_gap_ms": gap,
                    "leading_ms": leading,
                    "trailing_ms": trailing,
                    "flagged": not n
                    or bool(clock or pauses or late)
                    or max(leading, trailing) > 30000,
                }
            )
        if sum(l["ticks"] for l in lanes) != row["samples"]:
            raise HTTPException(409, "Recorder tick totals disagree")
        data = {
            "session": key,
            "state": row["state"],
            "reason": row["reason"],
            "feed": row["feed_id"],
            "windows": counts[0],
            "failed": counts[2],
            "recovered": counts[3],
            "duplicates": counts[4],
            "cursor_ms": row["cursor_ms"],
            "remaining_ms": row["until_ms"] - row["cursor_ms"],
            "symbols": lanes,
            "strict_arrivals": False,
            "complete_feed_verified": False,
        }
    return {**data, "digest": fingerprint(data)}


class Answer(Contract):
    symbol: str = Field(min_length=1, max_length=32)
    offset: int = Field(ge=0, le=480)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    choice: Literal["ABOVE", "BELOW", "INSIDE"]
    reasoning: str = Field(min_length=10, max_length=1000)


def sealed(conn, key, symbol, start, end):
    window = conn.execute(
        """SELECT attempt,committed_ms FROM tick_windows
        WHERE recording_id=? AND status IN ('READ','RECOVERED') AND until_ms>=?
        ORDER BY attempt LIMIT 1""",
        (key, end + OVERLAP_MS),
    ).fetchone()
    if not window:
        return None
    through = conn.execute(
        "SELECT sum(added) FROM tick_windows WHERE recording_id=? AND attempt<=?",
        (key, window[0]),
    ).fetchone()[0]
    # Read the original sequence prefix, never a rollup revised by a later poll.
    bars = engine._scan(conn, key, symbol, start, end, through)
    return {
        "attempt": window[0],
        "committed_ms": window[1],
        "position": through,
        "slots": engine.slots(bars, start, end, "M1"),
    }


def question(conn, key, symbol, offset):
    r = session(conn, key)
    if (
        r["state"] == "RUNNING"
        or not r["feed_id"]
        or symbol not in json.loads(r["symbols"])
    ):
        raise HTTPException(
            409, "Select a finished tick recording and a symbol it contains"
        )
    start = ((r["from_ms"] + 59999) // 60000 + offset) * 60000
    end = start + 6 * 60000
    if end + 60000 + OVERLAP_MS > r["cursor_ms"]:
        raise HTTPException(409, "Need seven finished M1 bars and overlap confirmation")
    prefix = sealed(conn, key, symbol, start, end)
    if (
        not prefix
        or len(prefix["slots"]) != 6
        or any(c["status"] != "OBSERVED" for c in prefix["slots"])
    ):
        raise HTTPException(
            409, "Missing observations in this six-minute window. Change the offset."
        )
    data = {
        "version": 1,
        "recording": key,
        "symbol": symbol,
        "feed": r["feed_id"],
        "offset": offset,
        "end": end,
        **prefix,
    }
    return {**data, "digest": fingerprint(data)}


def result(conn, q, answer):
    bids = [b["bid"] for b in q["slots"]]
    high = max(b["high"] for b in bids[:-1])
    low = min(b["low"] for b in bids[:-1])
    close = bids[-1]["close"]
    expected = "ABOVE" if close > high else "BELOW" if close < low else "INSIDE"
    next_window = sealed(conn, q["recording"], q["symbol"], q["end"], q["end"] + 60000)
    following = next_window["slots"][0] if next_window else None
    return {
        "journal_id": answer["journal_id"],
        "choice": answer["choice"],
        "reasoning": answer["reasoning"],
        "answer": expected,
        "high": high,
        "low": low,
        "close": close,
        "following": following,
    }


@router.get("/{key}/drill")
def drill(
    key: str,
    symbol: str = Query(min_length=1, max_length=32),
    offset: int = Query(0, ge=0, le=480),
):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        q = question(conn, key, symbol, offset)
        saved = conn.execute(
            "SELECT * FROM chart_exercises WHERE digest=?", (q["digest"],)
        ).fetchone()
        return {**q, "result": result(conn, q, saved) if saved else None}


@router.post("/{key}/drill")
def submit(key: str, answer: Answer):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        q = question(conn, key, answer.symbol, answer.offset)
        if q["digest"] != answer.digest:
            raise HTTPException(409, "Exercise changed. Reopen the exercise.")
        reviewed = result(conn, q, {**answer.model_dump(), "journal_id": None})
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        saved = conn.execute(
            "SELECT * FROM chart_exercises WHERE digest=?", (q["digest"],)
        ).fetchone()
        if saved:
            if (answer.choice, answer.reasoning) != (
                saved["choice"],
                saved["reasoning"],
            ):
                raise HTTPException(409, "An answer has already been recorded")
            uid = saved["journal_id"]
        else:
            tag = "correct" if answer.choice == reviewed["answer"] else "mistake"
            entry = JournalInput(
                kind="CHART",
                title=f"Range drill · {answer.symbol} · {tag}",
                tags=["practice", "range", tag],
                content=f"Recording {key} · M1 BID · offset {answer.offset} · close {q['end']} UTC ms · {q['digest']}\n"
                f"{answer.choice} · {answer.reasoning}\nObserved {reviewed['answer']} · range {reviewed['low']} to {reviewed['high']} · close {reviewed['close']}",
            )
            uid = domain.insert_journal(conn, entry)[0]
            conn.execute(
                "INSERT INTO chart_exercises VALUES (?,?,?,?,?)",
                (q["digest"], key, answer.choice, answer.reasoning, uid),
            )
    try:
        domain.journal_materialize()
    except OSError as exc:
        raise HTTPException(
            503, "Saved to SQLite. Retry the same answer to regenerate the journal."
        ) from exc
    return {**q, "result": {**reviewed, "journal_id": uid}}
