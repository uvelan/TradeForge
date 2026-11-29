"""Resolve the minute evidence for an exact, pinned Signal Explorer revision."""
from datetime import UTC, datetime, time, timedelta

from .london_setup import LONDON, available
from .replay_archive import MAX_BYTES, MAX_FILES, replay_catalog, saved_replay_window
from .storage import verified_partition_file


def workspace_lanes(session, revision, original):
    source = revision["provenance"]
    minutes = {"M1": 1, "M5": 5, "M15": 15}.get(source["timeframe"])
    cutoff = revision.get("chart_cutoff")
    transition = next((item for item in revision["transitions"] if item["status"] == revision["status"]), {})
    if not minutes or not cutoff or transition.get("time") != cutoff:
        raise ValueError("Choose an exact M1, M5 or M15 signal transition with a recorded cutoff")
    day = datetime.fromtimestamp(cutoff, UTC).astimezone(LONDON).date()
    midnight = datetime.combine(day, time(), LONDON)
    start, end = int(midnight.timestamp()), int((midnight + timedelta(days=1)).timestamp())
    end = min(end, int(datetime.now(UTC).timestamp()))
    panes = {}
    with replay_catalog() as catalog:
        for side, symbol in (("primary","EURUSD"),("comparison","GBPUSD")):
            lane = source[side]
            if (lane["source"],lane["symbol"],lane["price_basis"]) != ("DUKASCOPY_SAVED",symbol,"BID") or lane["feed_id"] != source["primary"]["feed_id"]:
                raise ValueError("London requires EURUSD and GBPUSD BID on the same archived feed")
            if not (lane.get("partitions") or (lane.get("dataset_id") and lane.get("sha256"))):
                raise ValueError(f"{symbol} has no pinned signal evidence")
            cursor,resolver=catalog
            pins=lane.get("partitions") or [{"id":lane["dataset_id"],"sha256":lane["sha256"]}]
            if len(pins)>MAX_FILES:
                raise ValueError("Signal partition count exceeds the read budget")
            remaining=MAX_BYTES
            for pin in pins:
                part=cursor.execute("SELECT rowid AS _snapshot_rowid,* FROM datasets WHERE id=?",(pin["id"],)).fetchone()
                if (not part or part["sha256"]!=pin["sha256"] or part["feed_id"]!=lane["feed_id"] or
                        (part["symbol"],part["timeframe"],part["price_basis"])!=(symbol,source["timeframe"],"BID")):
                    raise ValueError(f"{symbol} original signal partition unavailable or changed")
                snapshot=resolver.artifact(part,max_bytes=remaining) if resolver else verified_partition_file(part,max_bytes=remaining)
                with snapshot as file:
                    remaining-=file.seek(0,2)
            exact = session["market"] if side=="primary" else session["views"]["comparison"]
            if not original[side] or exact["candles"] != original[side]:
                raise ValueError(f"{symbol} signal evidence changed since exact replay")
            lower = min(start, min(b["time"] for b in original[side]))
            pane = saved_replay_window(catalog,"DUKASCOPY",symbol,"M1",lower,end,60,5000,end,feed_id=lane["feed_id"])
            rows = {b["time"]:b for b in pane["candles"]}
            for bar in original[side]:
                times = range(bar["time"],bar["time"]+minutes*60,60)
                if any(t not in rows or available(rows[t]) > cutoff for t in times):
                    raise ValueError(f"{symbol} M1 witnesses unavailable at the signal cutoff for {bar['time']}")
                children = [rows[t] for t in times]
                observed = (children[0]["open"],max(r["high"] for r in children),min(r["low"] for r in children),children[-1]["close"])
                if observed != tuple(bar[k] for k in ("open","high","low","close")):
                    raise ValueError(f"{symbol} M1 prices disagree with signal candle {bar['time']}")
            if cutoff-60 not in rows or available(rows[cutoff-60]) != cutoff:
                raise ValueError(f"{symbol} has no exact minute close at the selected signal clock")
            panes[side] = dict(pane,symbol=symbol,timeframe="M1",source="DUKASCOPY_SAVED",synthetic=False,
                               latest_unconfirmed=False,source_completeness="UNVERIFIED")
    return panes, cutoff, start, end
