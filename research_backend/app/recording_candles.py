"""Read-only UTC candle projections for one finalized MT5 tick recording."""

from fastapi import HTTPException

from . import db
from .recording_engine import minutes_for, slots


def preview(info, symbol, timeframe):
    run = info.get("ticks")
    if not run or info["state"] == "RUNNING":
        raise HTTPException(409, "Select a finished tick recording")
    if symbol not in info["symbols"]:
        raise HTTPException(422, "Choose an exact symbol from this recording")

    start, end = run["from_ms"], run["cursor_ms"]
    with db.transaction() as conn:
        conn.execute("BEGIN")
        minutes = minutes_for(conn, info["id"], symbol, start, end, info["samples"], info["samples"])
    candles = slots(minutes, start, end, timeframe)
    return dict(recording_id=info["id"], parent_id=run["parent_id"], feed_id=info["feed_id"],
                symbol=symbol, timeframe=timeframe, from_ms=start, through_exclusive_ms=end,
                tick_count=sum(s["tick_count"] for s in candles), slots=candles,
                coverage_verified=False)
