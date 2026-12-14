"""Minute projections committed with the recorder. Sequence is the replay clock."""

import json
from collections import defaultdict
from math import isfinite

from fastapi import HTTPException

from .tick_history import OVERLAP_MS

MINUTE = 60_000
FRAMES = {"M1": 1, "M2": 2, "M3": 3, "M5": 5, "M10": 10, "M15": 15, "M30": 30, "H1": 60, "H4": 240}
SIDES = ("bid", "ask")


def _add(bar, sequence, stamp, ordinal, bid, ask, late):
    if not (0 < bid <= ask and isfinite(ask)):
        raise HTTPException(409, "Invalid recorded price")
    order = [stamp, ordinal]
    if not bar:
        bar.update(first=order, last=order, first_seq=sequence, count=0, late=0)
        for side, price in zip(SIDES, (bid, ask)):
            bar[side] = {"open": price, "high": price, "low": price, "close": price}
    for side, price in zip(SIDES, (bid, ask)):
        values = bar[side]
        if order < bar["first"]:
            values["open"] = price
        if order > bar["last"]:
            values["close"] = price
        values["high"] = max(values["high"], price)
        values["low"] = min(values["low"], price)
    bar.update(
        first=min(order, bar["first"]),
        last=max(order, bar["last"]),
        last_seq=sequence,
        count=bar["count"] + 1,
        late=bar["late"] + late,
    )


def update_minutes(conn, key, previous, ticks, cursor):
    """Touch only changed minutes, including any late rows in the overlap."""
    if previous:
        owner = conn.execute("SELECT samples FROM recording_rollups WHERE recording_id=?", (key,)).fetchone()
        if not owner or owner[0] != previous:
            return  # Legacy session. The read path can always rebuild from immutable ticks.
    changed = {}
    for sequence, tick in enumerate(ticks, previous + 1):
        stamp = tick.market_utc_ms
        identity = (key, tick.symbol, stamp // MINUTE)
        if identity not in changed:
            old = conn.execute(
                """SELECT payload FROM recording_minutes
                WHERE recording_id=? AND symbol=? AND minute=?""",
                identity,
            ).fetchone()
            changed[identity] = json.loads(old[0]) if old else {}
        _add(changed[identity], sequence, stamp, tick.ordinal, tick.bid, tick.ask, int(stamp < cursor))
    conn.executemany(
        """INSERT INTO recording_minutes(recording_id,symbol,minute,payload)
        VALUES(?,?,?,?) ON CONFLICT(recording_id,symbol,minute) DO UPDATE SET payload=excluded.payload""",
        ((*identity, json.dumps(bar, allow_nan=False)) for identity, bar in changed.items()),
    )
    conn.execute(
        """INSERT INTO recording_rollups VALUES(?,?) ON CONFLICT(recording_id)
        DO UPDATE SET samples=excluded.samples""",
        (key, previous + len(ticks)),
    )


def _scan(conn, key, symbol, start, end, through):
    bars = defaultdict(dict)
    rows = conn.execute(
        """SELECT sequence,market_utc_ms,ordinal,bid,ask,late FROM recorded_ticks
        WHERE recording_id=? AND symbol=? AND market_utc_ms>=? AND market_utc_ms<?
        AND sequence<=? ORDER BY market_utc_ms,ordinal""",
        (key, symbol, start, end, through),
    )
    for seq, stamp, ordinal, bid, ask, late in rows:
        _add(bars[stamp // MINUTE], seq, stamp, ordinal, bid, ask, late)
    return bars


def minutes_for(conn, key, symbol, start, end, total, through):
    owner = conn.execute("SELECT samples FROM recording_rollups WHERE recording_id=?", (key,)).fetchone()
    if not owner or owner[0] != total:
        return _scan(conn, key, symbol, start, end, through)
    bars = {}
    for minute, payload in conn.execute(
        """SELECT minute,payload FROM recording_minutes
        WHERE recording_id=? AND symbol=? AND minute>=? AND minute<? ORDER BY minute""",
        (key, symbol, start // MINUTE, (end + MINUTE - 1) // MINUTE),
    ):
        bar = json.loads(payload)
        if through < bar["first_seq"]:
            continue
        if through < bar["last_seq"] or bar["last"][0] >= end:
            # A late tick can revise a prior minute. Never expose that revision on rewind.
            bars.update(_scan(conn, key, symbol, minute * MINUTE, min(end, (minute + 1) * MINUTE), through))
        else:
            bars[minute] = bar
    return bars


def slots(minutes, start, end, frame):
    if end <= start:
        return []
    count = FRAMES[frame]
    step = count * MINUTE
    result = []
    for slot in range(start // step * step, end, step):
        parts = [minutes[m] for m in range(slot // MINUTE, slot // MINUTE + count) if m in minutes]
        clipped = slot < start or slot + step > end
        status = "EMPTY" if not parts else "PARTIAL" if clipped or len(parts) < count else "OBSERVED"
        bar = {
            "open_ms": slot,
            "status": status,
            "clipped": clipped,
            "minutes_with_ticks": len(parts),
            "tick_count": sum(p["count"] for p in parts),
            "late_count": sum(p["late"] for p in parts),
        }
        for side in SIDES:
            bar[side] = (
                {
                    "open": parts[0][side]["open"],
                    "close": parts[-1][side]["close"],
                    "high": max(p[side]["high"] for p in parts),
                    "low": min(p[side]["low"] for p in parts),
                }
                if parts
                else None
            )
        result.append(bar)
    return result


def monitor(candles, end, frame, side):
    """Only contiguous, closed, observed buckets may contribute to a signal."""
    history = []
    signal = None
    for candle in candles:
        candle["sma5"] = candle["sma10"] = None
        candle["closed"] = candle["open_ms"] + FRAMES[frame] * MINUTE <= end
        if not candle["closed"]:
            break
        if candle["status"] != "OBSERVED":
            history.clear()
            signal = None
            continue
        price = candle[side]
        if len(history) >= 5:
            signal = breakout(history[-5:], price, candle["open_ms"] + FRAMES[frame] * MINUTE)
        history.append(price)
        for n in (5, 10):
            if len(history) >= n:
                candle[f"sma{n}"] = sum(b["close"] / n for b in history[-n:])
    return signal


def watch_close(conn, window, run_start, now):
    """Persist research events after the next overlap can no longer revise the close."""
    closed = (window.end - OVERLAP_MS) // MINUTE * MINUTE
    if closed <= window.cursor - OVERLAP_MS or closed - 6 * MINUTE < run_start:
        return
    for symbol in window.symbols:
        rows = conn.execute(
            """SELECT payload FROM recording_minutes WHERE recording_id=? AND symbol=?
            AND minute>=? AND minute<? ORDER BY minute""",
            (window.key, symbol, closed // MINUTE - 6, closed // MINUTE),
        )
        prices = [json.loads(r[0])["bid"] for r in rows]
        if len(prices) != 6:
            continue
        signal = breakout(prices[:-1], prices[-1], closed)
        if signal["state"] != "INSIDE":
            conn.execute(
                """INSERT INTO recording_breakouts
                (recording_id,attempt,symbol,closed_ms,detected_ms,state,price,high,low)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    window.key,
                    window.attempt,
                    symbol,
                    closed,
                    now,
                    signal["state"],
                    signal["close"],
                    signal["high"],
                    signal["low"],
                ),
            )


def breakout(history, price, closed):
    high = max(b["high"] for b in history)
    low = min(b["low"] for b in history)
    state = "ABOVE" if price["close"] > high else "BELOW" if price["close"] < low else "INSIDE"
    return {"state": state, "high": high, "low": low, "close": price["close"], "closed_ms": closed}


def _gaps(bars, start, end):
    missing = []
    if end > start:
        for m in range(start // MINUTE, (end + MINUTE - 1) // MINUTE):
            if m in bars:
                continue
            if missing and missing[-1][1] == m * MINUTE:
                missing[-1][1] = min(end, (m + 1) * MINUTE)
            else:
                missing.append([max(start, m * MINUTE), min(end, (m + 1) * MINUTE)])
    return missing


def _silence(minutes, start, end):
    # Every intra-minute separation is <60s. Only cross-minute and edge
    # differences can exceed that threshold, even after a late revision.
    previous = start
    long_gaps = []
    for minute in sorted(minutes):
        bar = minutes[minute]
        if bar["first"][0] - previous > MINUTE:
            long_gaps.append([previous, bar["first"][0]])
        previous = bar["last"][0]
    if end - previous > MINUTE:
        long_gaps.append([previous, end])
    return long_gaps


def read_frame(conn, info, frame, side, position):
    run = info.get("ticks")
    if not run:
        raise HTTPException(409, "Tick recording required")
    key, total = info["id"], info["samples"]
    if position is not None and info["state"] == "RUNNING":
        raise HTTPException(409, "Stop recording before replay")
    through = total if position is None else position
    if through > total:
        raise HTTPException(422, "Sequence exceeds the recording")
    start, end = run["from_ms"], run["cursor_ms"]
    tape = [
        dict(row)
        for row in conn.execute(
            """SELECT sequence,symbol,market_utc_ms,received_utc_ms,
        ordinal,bid,ask,late,attempt FROM recorded_ticks WHERE recording_id=? AND sequence<=?
        ORDER BY sequence DESC LIMIT 12""",
            (key, through),
        )
    ]
    if through and (not tape or tape[0]["sequence"] != through):
        raise HTTPException(409, "Missing recording sequence")
    watermark = end
    if through < total:
        end = watermark = start
        if through:
            # Previous completed reads establish a lower bound for late additions.
            previous = conn.execute(
                "SELECT cursor_ms FROM tick_windows WHERE recording_id=? AND attempt=?",
                (key, tape[0]["attempt"]),
            ).fetchone()[0]
            # The last millisecond can have more occurrences. A displayed
            # tick alone cannot close the bucket at the next boundary.
            watermark = max(previous, tape[0]["market_utc_ms"])
            end = max(previous, tape[0]["market_utc_ms"] + 1)
    lanes = []
    for symbol in info["symbols"]:
        bars = minutes_for(conn, key, symbol, start, end, info.get("source_total", total), through)
        candles = slots(bars, start, end, frame)
        if candles and watermark < end and end % (FRAMES[frame] * MINUTE) == 0:
            candles[-1]["status"] = "PARTIAL" if candles[-1]["tick_count"] else "EMPTY"
            candles[-1]["clipped"] = True
        latest = max(bars.values(), key=lambda b: b["last"]) if bars else None
        lanes.append(
            {
                "symbol": symbol,
                "slots": candles,
                "gaps": _gaps(bars, start, end),
                "silences": _silence(bars, start, end),
                "signal": monitor(candles, watermark, frame, side),
                "last_ms": latest["last"][0] if latest else None,
                "tick_count": sum(b["count"] for b in bars.values()),
                "late_count": sum(b["late"] for b in bars.values()),
            }
        )
    if sum(lane["tick_count"] for lane in lanes) != through:
        raise HTTPException(409, "Tick count disagrees with the recording")
    # Only completed batches can disclose their persisted monitor events.
    attempt = run["attempts"] if through == total else tape[0]["attempt"] - 1 if tape else 0
    events = [
        dict(row)
        for row in conn.execute(
            """SELECT symbol,closed_ms,detected_ms,state,price,high,low
        FROM recording_breakouts WHERE recording_id=? AND attempt<=?
        ORDER BY closed_ms DESC,symbol DESC LIMIT 20""",
            (key, attempt),
        )
    ]
    return {
        "events": events,
        "id": key,
        "feed_id": info["feed_id"],
        "parent_id": run["parent_id"],
        "state": info["state"],
        "total": total,
        "position": through,
        "from_ms": start,
        "end_ms": end,
        "timeframe": frame,
        "side": side,
        "lanes": lanes,
        "tape": tape,
        "coverage_verified": False,
        "recover_until_ms": info.get("recover_until_ms") if through == total else None,
        "recovered_by": info.get("recovered_by") if through == total else None,
        "latest_error": (info["reason"] or run["last_error"]) if through == total else None,
        "retries": run["retries"] if through == total else 0,
        "recovered_windows": run["recovered_windows"] if through == total else None,
        "duplicates": run["duplicates"] if through == total else None,
    }
