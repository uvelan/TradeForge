"""Closed-bar research rules over committed tick windows. Never reads the terminal."""

import asyncio
from bisect import bisect_left
from dataclasses import dataclass
from decimal import Decimal
import json
import logging
from time import time_ns
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .worker_lifecycle import owned_thread
from . import db
from .recording_engine import FRAMES, MINUTE, minutes_for, slots
from .tick_history import OVERLAP_MS

log = logging.getLogger(__name__)
MAX_BATCH_MS = 30 * MINUTE


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True, allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=48)
    kind: Literal["BREAKOUT", "SMA_CROSS", "FVG", "LEVEL_CROSS", "RECLAIM", "ENGULF",
                  "INSIDE_BREAK", "BREAK_RETEST", "SWEEP_SHIFT"]
    symbol: str = Field(default="*", pattern=r"^(\*|[A-Za-z0-9][A-Za-z0-9._#+-]{0,31})$")
    frame: Literal["M1", "M2", "M3", "M5", "M10", "M15", "M30", "H1"] = "M1"
    side: Literal["bid", "ask"] = "bid"
    direction: Literal["BOTH", "UP", "DOWN"] = "BOTH"
    lookback: int | None = Field(None, ge=2, le=50)
    level: float | None = Field(None, gt=0)

    @model_validator(mode="after")
    def check_inputs(self):
        if (self.kind == "LEVEL_CROSS") != (self.level is not None):
            raise ValueError("A positive level is required only for a level crossing")
        if (self.kind == "BREAKOUT") != (self.lookback is not None):
            raise ValueError("Specify 2 to 50 prior bars only for a range breakout")
        if self.width * FRAMES[self.frame] >= 480:
            raise ValueError("Allow time for overlap confirmation within the eight-hour maximum")
        return self

    @property
    def width(self):
        if self.kind == "BREAKOUT":
            return self.lookback + 1
        return {"SMA_CROSS": 11, "FVG": 3, "LEVEL_CROSS": 2, "RECLAIM": 2,
                "ENGULF": 2, "INSIDE_BREAK": 3, "BREAK_RETEST": 3, "SWEEP_SHIFT": 3}[self.kind]


def evaluate(rule, bars):
    """Evaluate one exact UTC suffix. Equality never triggers the current crossing."""
    prices = [bar[rule.side] for bar in bars]
    last = prices[-1]
    close = last["close"]
    if rule.kind == "BREAKOUT":
        high = max(p["high"] for p in prices[:-1])
        low = min(p["low"] for p in prices[:-1])
        up, down = close > high, close < low
        proof = dict(high=high, low=low)
    elif rule.kind == "RECLAIM":
        ref = prices[0]
        inside = ref["low"] < close < ref["high"]
        up = inside and last["low"] < ref["low"] and last["high"] <= ref["high"]
        down = inside and last["high"] > ref["high"] and last["low"] >= ref["low"]
        proof = dict(high=ref["high"], low=ref["low"])
    elif rule.kind == "ENGULF":
        ref = prices[0]
        up = last["open"] < ref["close"] < ref["open"] < close
        down = last["open"] > ref["close"] > ref["open"] > close
        proof = dict(previous_open=ref["open"], previous_close=ref["close"])
    elif rule.kind in ("INSIDE_BREAK", "BREAK_RETEST", "SWEEP_SHIFT"):
        ref, middle, _ = prices
        high, low = ref["high"], ref["low"]
        proof = dict(high=high, low=low, middle_high=middle["high"],
                     middle_low=middle["low"], middle_close=middle["close"])
        if rule.kind == "INSIDE_BREAK":
            inside = low < middle["low"] <= middle["high"] < high
            up, down = inside and close > high, inside and close < low
        elif rule.kind == "BREAK_RETEST":
            up = middle["close"] > high and low < last["low"] <= high < close
            down = middle["close"] < low and high > last["high"] >= low > close
        else:
            inside = low < middle["close"] < high
            up = inside and middle["low"] < low and middle["high"] <= high and close > high
            down = inside and middle["high"] > high and middle["low"] >= low and close < low
    elif rule.kind == "FVG":
        up, down = last["low"] > prices[0]["high"], last["high"] < prices[0]["low"]
        proof = dict(lower=prices[0]["high"] if up else last["high"],
                     upper=last["low"] if up else prices[0]["low"])
    elif rule.kind == "SMA_CROSS":
        # SMA5 - SMA10 has the sign of the difference of the two five-close sums.
        values = [Decimal(str(p["close"])) for p in prices]
        previous = sum(values[5:10]) - sum(values[:5])
        current = sum(values[6:]) - sum(values[1:6])
        up, down = previous <= 0 < current, previous >= 0 > current
        proof = dict(previous_delta=str(previous / 10), delta=str(current / 10))
    else:
        prev = prices[-2]["close"]
        up, down = prev <= rule.level < close, prev >= rule.level > close
        proof = dict(previous=prev, level=rule.level)
    if not (up or down):
        return None
    direction = "UP" if up else "DOWN"
    if rule.direction not in ("BOTH", direction):
        return None
    return direction, dict(close=close, first_open_ms=bars[0]["open_ms"], **proof)


def _boundaries(conn, run, stop):
    # Include empty reads. An empty attempt can seal a close without changing the tick sequence.
    rows = conn.execute("""SELECT attempt,until_ms,committed_ms,added FROM tick_windows
        WHERE recording_id=? AND attempt>? AND status IN ('READ','RECOVERED') ORDER BY attempt""",
        (run["recording_id"], run["last_attempt"]))
    position = run["last_position"]
    ends, windows = [], []
    for row in rows:
        position += row["added"]
        if row["until_ms"] > run["processed_ms"]:
            ends.append(row["until_ms"])
            windows.append((row["attempt"], position, row["until_ms"], row["committed_ms"]))
        if row["until_ms"] >= stop + OVERLAP_MS:
            break
    if not ends or ends[-1] < stop + OVERLAP_MS or position > run["samples"]:
        raise ValueError("Missing recording window at the confirmation boundary")
    return ends, windows


@dataclass
class Counts:
    evaluated: int = 0
    skipped: int = 0


def _matches(conn, run, stop, counts, ends, windows):
    rules = [Rule.model_validate(rule) for rule in json.loads(run["rules"])]
    key, start, total = run["recording_id"], run["from_ms"], run["samples"]
    for symbol in json.loads(run["symbols"]):
        selected = [(i, r) for i, r in enumerate(rules) if r.symbol in ("*", symbol)]
        if not selected:
            continue
        # Keep just enough history for the first new close of each aligned timeframe.
        left = max(start, min((run["processed_ms"] // step - rule.width + 1) * step
                              for _, rule in selected for step in [FRAMES[rule.frame] * MINUTE]))
        bars = minutes_for(conn, key, symbol, left, stop, total, total)
        frames = {}
        for index, rule in selected:
            if rule.frame not in frames:
                frames[rule.frame] = slots(bars, left, stop, rule.frame)
            candles = frames[rule.frame]
            for i in range(rule.width, len(candles) + 1):
                closed = candles[i - 1]["open_ms"] + FRAMES[rule.frame] * MINUTE
                if not run["processed_ms"] < closed <= stop:
                    continue
                suffix = candles[i - rule.width:i]
                if any(bar["status"] != "OBSERVED" for bar in suffix):
                    counts.skipped += 1
                    continue
                counts.evaluated += 1
                match = evaluate(rule, suffix)
                if match:
                    direction, proof = match
                    cutoff = windows[bisect_left(ends, closed + OVERLAP_MS)]
                    yield (run["id"], index, symbol, direction, closed, *cutoff,
                           json.dumps(proof, allow_nan=False, sort_keys=True))


def pending():
    return db.one("""SELECT w.id,w.processed_ms FROM recording_watch_runs w JOIN tick_runs t ON t.recording_id=w.recording_id
        JOIN quote_recordings r ON r.id=t.recording_id WHERE w.state='PENDING'
        AND (r.state!='RUNNING' OR t.cursor_ms-? >= (w.processed_ms/?+1)*?)
        ORDER BY w.origin,w.id LIMIT 1""", (OVERLAP_MS, MINUTE, MINUTE))


def advance(run_id):
    """Compute outside the write lock. Only one worker may publish each checkpoint."""
    with db.transaction() as conn:
        conn.execute("BEGIN")
        run = conn.execute("""SELECT w.*,v.rules,t.from_ms,t.cursor_ms,r.state AS recording_state,r.samples,r.symbols
            FROM recording_watch_runs w JOIN recording_watches v USING(revision)
            JOIN tick_runs t USING(recording_id) JOIN quote_recordings r ON r.id=t.recording_id
            WHERE w.id=? AND w.state='PENDING'""", (run_id,)).fetchone()
        if not run:
            return
        previous = run["processed_ms"]
        sealed = (run["cursor_ms"] - OVERLAP_MS) // MINUTE * MINUTE
        stop = max(previous, min(sealed, previous // MINUTE * MINUTE + MAX_BATCH_MS))
        done = run["recording_state"] != "RUNNING" and stop >= sealed
        if previous == stop and not done:
            return
        counts = Counts()
        events = []
        attempt, position = run["last_attempt"], run["last_position"]
        if previous < stop:
            ends, windows = _boundaries(conn, run, stop)
            events = list(_matches(conn, run, stop, counts, ends, windows))
            attempt, position = windows[-1][:2]
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("""UPDATE recording_watch_runs SET processed_ms=?,state=?,
                evaluated=evaluated+?,skipped=skipped+?,last_attempt=?,last_position=?
                WHERE id=? AND state='PENDING' AND processed_ms=?""",
                (stop, "COMPLETE" if done else "PENDING", counts.evaluated, counts.skipped,
                 attempt, position, run_id, previous)).rowcount:
            return
        now = time_ns() // 1_000_000
        conn.executemany("""INSERT INTO recording_alerts(run_id,rule_index,symbol,direction,closed_ms,
            attempt,position,end_ms,committed_ms,evidence,detected_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            [(*event, now) for event in sorted(events, key=lambda e: (e[4], e[1], e[2]))])


async def supervise(stop):
    while not stop.is_set():
        job = None
        try:
            job = await owned_thread(pending)
            if job:
                await owned_thread(advance, job["id"])
                continue
        except Exception:
            log.exception("Recording watch computation failed")
            if job:
                try:
                    await owned_thread(mark_failed, job["id"], job["processed_ms"])
                except Exception:
                    log.exception("Recording watch status unavailable")
        try:
            await asyncio.wait_for(stop.wait(), 1)
        except TimeoutError:
            pass


def mark_failed(run_id, expected_ms):
    with db.transaction() as conn:
        conn.execute("""UPDATE recording_watch_runs SET state='ERROR'
                        WHERE id=? AND state='PENDING' AND processed_ms=?""", (run_id, expected_ms))
