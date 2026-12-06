"""Read-only partition reader for a hash-pinned quote experiment."""
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pyarrow.parquet as pq

NY = ZoneInfo("America/New_York")
IST = ZoneInfo("Asia/Kolkata")


def stamp(day, hour=0):
    return int(datetime.combine(day, time(hour), NY).timestamp())


@dataclass(frozen=True)
class Bar:
    t: int
    o: int
    h: int
    l: int
    c: int
    v: int

    def record(self):
        return asdict(self)


def group_minutes(ms, bid):
    if not len(ms):
        return {}
    minute = (ms // 60000) * 60
    first = np.r_[0, np.flatnonzero(minute[1:] != minute[:-1]) + 1]
    stop = np.r_[first[1:], len(ms)]
    packed = zip(minute[first], bid[first], np.maximum.reduceat(bid, first),
                 np.minimum.reduceat(bid, first), bid[stop-1], stop-first)
    bars = [Bar(*map(int, row)) for row in packed]
    return {bar.t:bar for bar in bars}


def aggregate(minutes, start, interval):
    parts = [minutes.get(t) for t in range(start, start+interval, 60)]
    if any(b is None for b in parts):
        return None
    return Bar(start, parts[0].o, max(b.h for b in parts), min(b.l for b in parts),
               parts[-1].c, sum(b.v for b in parts))


class Market:
    def __init__(self, root, manifest, symbol):
        self.root = Path(root)
        self.parts = {p["day"]:p for p in manifest["partitions"] if p["symbol"] == symbol}
        self.load = lru_cache(maxsize=8)(self._load)

    def _load(self, day):
        part = self.parts.get(str(day))
        if not part or "error" in part:
            return np.empty((0,3), dtype=np.int64), {}
        path = self.root / part["file"]
        if path.name != part["file"] or sha256(path.read_bytes()).hexdigest() != part["sha256"]:
            raise ValueError(f"Quote partition mismatch: {path.name}")
        tab = pq.read_table(path, columns=["ms","bid","ask"])
        if tab.num_rows != part["rows"]:
            raise ValueError(f"Row count mismatch: {path.name}")
        ticks = np.column_stack([tab[c].to_numpy() for c in tab.column_names])
        return ticks, group_minutes(ticks[:,0], ticks[:,1])

    def session(self, day):
        # 00:00 through 05:00 NY is entirely within one UTC date.
        q, minutes = self.load(day)
        previous_close = day - timedelta(days=1)
        while previous_close.weekday() > 4:
            previous_close -= timedelta(days=1)
        start = stamp(previous_close-timedelta(days=1),17)
        end = stamp(previous_close,17)
        previous_minutes = self.load(previous_close-timedelta(days=1))[1] | self.load(previous_close)[1]
        previous = aggregate(previous_minutes, start, end-start)
        return q, minutes, previous
