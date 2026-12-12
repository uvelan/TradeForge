"""Read-only UTC candle projections for one finalized MT5 tick recording."""
from collections import Counter
from math import isfinite

from fastapi import HTTPException

from . import db
from .storage import fold_ticks

_FIELDS = ("open", "high", "low", "close")


def preview(info, symbol, timeframe):
    run = info.get("ticks")
    if not run or info["state"] == "RUNNING":
        raise HTTPException(409, "Select a finished tick recording")
    if symbol not in info["symbols"]:
        raise HTTPException(422, "Choose an exact symbol from this recording")

    start, end = run["from_ms"], run["cursor_ms"]
    minutes = {"M1": 1, "M5": 5}[timeframe]
    width = minutes * 60_000
    first = start // width * width
    occupied = set()
    late = Counter()

    def ordered(conn):
        # The unique tick key supports this range scan. Preserve market order
        # even when a late observation was appended after newer market events.
        rows = conn.execute("""SELECT market_utc_ms, bid, ask, late FROM recorded_ticks
            WHERE recording_id=? AND symbol=? AND market_utc_ms>=? AND market_utc_ms<?
            ORDER BY market_utc_ms, ordinal""", (info["id"], symbol, start, end))
        for stamp, bid, ask, delayed in rows:
            if not (0 < bid <= ask and isfinite(ask)):
                raise HTTPException(409, "Invalid recorded price")
            occupied.add(stamp // 60_000)
            if delayed:
                late[stamp // width] += 1
            # Recorder prices are already in quote currency units.
            yield dict(time=stamp // 1000, bid_units=bid, ask_units=ask, scale=1)

    # Final sessions cannot acquire new rows. Read only their own committed
    # prefix, independently of any linked recovery and its receipt times.
    with db.transaction() as conn:
        bars = {bar["time"] * 1000: bar for bar in fold_ticks(ordered(conn), minutes)}

    slots = []
    for slot in range(first, end if end > start else first, width):
        bar = bars.get(slot)
        clipped = slot < start or slot + width > end
        seen = sum(slot // 60_000 + i in occupied for i in range(minutes))
        status = "EMPTY" if not bar else "PARTIAL" if clipped or seen < minutes else "OBSERVED"
        slots.append(dict(
            open_ms=slot, status=status, clipped=clipped, minutes_with_ticks=seen,
            tick_count=bar["volume"] if bar else 0, late_count=late[slot // width],
            bid={k: bar[k] for k in _FIELDS} if bar else None,
            ask={k: bar["ask_" + k] for k in _FIELDS} if bar else None,
        ))
    return dict(recording_id=info["id"], parent_id=run["parent_id"], feed_id=info["feed_id"],
                symbol=symbol, timeframe=timeframe, from_ms=start, through_exclusive_ms=end,
                tick_count=sum(s["tick_count"] for s in slots), slots=slots,
                coverage_verified=False)
