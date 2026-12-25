"""Certify additional prior-day bid minutes against same-feed historical ticks."""
import argparse
from datetime import date, timedelta
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .midnight_archive import days, SYMBOLS
from .midnight_context_audit import previous_window
from .midnight_dukascopy import verified_files, BAR_REPO, points


def source_bars(cache, feed, symbol, start, end):
    if feed == "mt5:MetaQuotes-Demo":
        path = cache / f"{symbol}-mt5.parquet"
        tab = pq.read_table(path)
        return np.column_stack([tab[c].to_numpy() for c in ("t", "open", "high", "low", "close", "n")]), [
            dict(symbol=symbol, file=path.name, sha256=sha256(path.read_bytes()).hexdigest())]
    if feed == "exness:standard":
        # The Exness archive contains ticks only. Do not borrow another feed's bars.
        return np.empty((0, 6), dtype=np.int64), []
    if feed != "dukascopy:archived":
        raise ValueError("Unknown M1 source")
    chunks, sources = [], []
    for _, path, source in verified_files(cache, BAR_REPO, symbol, start - timedelta(days=8), end):
        tab = pq.read_table(path)
        # This mirror uses an NY wall label with a UTC suffix. Require exact
        # price and count agreement on the overlap after converting the label.
        labels = tab["minute"].to_pandas().dt.tz_localize(None)
        instants = labels.dt.tz_localize("America/New_York", ambiguous="raise", nonexistent="raise")
        seconds = pa.Array.from_pandas(instants).cast(pa.timestamp("s", tz="UTC")).cast(pa.int64()).to_numpy()
        prices = [points(tab[c]) for c in ("open", "high", "low", "close")]
        chunks.append(np.column_stack([seconds, *prices, tab["n"].cast(pa.int64()).to_numpy()]))
        sources.append(source)
    return np.vstack(chunks), sources


def checked_minutes(ticks, bars):
    if (not len(bars) or len(ticks) < 1000 or len(bars) < 1000):
        return "insufficient", []
    t, o, h, l, c, n = bars.T
    if (np.any(t % 60) or np.any(np.diff(t) <= 0) or np.any(n <= 0) or np.any(l <= 0)
            or np.any(l > np.minimum(o,c)) or np.any(h < np.maximum(o,c))):
        return "invalid", []
    overlap, i, j = np.intersect1d(ticks[:, 0], t, return_indices=True)
    if len(overlap) < 1000:
        return "insufficient", []
    if not np.array_equal(ticks[i], bars[j]):
        return "conflict", []
    return "verified", bars[~np.isin(t, overlap)].tolist()


def build(cache, folder, start, end):
    raw = (folder / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    parts = {(r["symbol"], r["day"]): r for r in manifest["partitions"]}
    output = dict(feed=manifest["feed"], quote_manifest_sha256=sha256(raw).hexdigest(),
                  sources=[], sessions={}, schema=1)
    for symbol in SYMBOLS:
        bars, sources = source_bars(cache, manifest["feed"], symbol, start, end)
        if np.any(np.diff(bars[:, 0]) <= 0):
            raise ValueError("Unordered or ambiguous M1 archive")
        output["sources"].extend(sources)

        @lru_cache(maxsize=6)
        def ticks(day):
            p = parts[(symbol, str(day))]
            if "error" in p:
                return np.empty((0, 6), dtype=np.int64)
            path = folder / p["file"]
            if path.name != p["file"] or sha256(path.read_bytes()).hexdigest() != p["sha256"]:
                raise ValueError("Quote checksum mismatch")
            tab = pq.read_table(path, columns=["ms", "bid"])
            if len(tab) != p["rows"]:
                raise ValueError("Tick count mismatch")
            if not len(tab):
                return np.empty((0, 6), dtype=np.int64)
            minute = tab["ms"].to_numpy() // 60000 * 60
            price = tab["bid"].to_numpy()
            if manifest["feed"] == "mt5:MetaQuotes-Demo":
                # MT5 bid candles count the opening tick and subsequent bid changes.
                # This is solely for certifying D1 evidence, never signal volume.
                keep = np.r_[True, (np.diff(minute) != 0) | (np.diff(price) != 0)]
                minute, price = minute[keep], price[keep]
            i = np.r_[0, np.flatnonzero(np.diff(minute)) + 1]
            j = np.r_[i[1:], len(price)]
            return np.column_stack((minute[i], price[i], np.maximum.reduceat(price, i),
                                    np.minimum.reduceat(price, i), price[j-1], j-i))

        for day in days(start, end + timedelta(days=1)):
            if day.weekday() > 4:
                continue
            a, b, minute = previous_window(day)
            left, right = minute * 60, (minute + 1440) * 60
            i, j = bars[:, 0].searchsorted([left, right])
            if j - i < 1000:
                status, extra = "insufficient", []
            else:
                observed = np.vstack([ticks(a), ticks(b)])
                observed = observed[(observed[:, 0] >= left) & (observed[:, 0] < right)]
                status, extra = checked_minutes(observed, bars[i:j])
            output["sessions"][f"{symbol}/{day}"] = dict(status=status, extra=extra)
        print(symbol, len(output["sessions"]), flush=True)
    path = folder / "verified-m1.json"
    if path.exists():
        raise ValueError("Use a fresh archive to preserve existing M1 pins")
    path.write_text(json.dumps(output, sort_keys=True, separators=(",", ":")), encoding="utf8")
    from collections import Counter
    print(Counter(r["status"] for r in output["sessions"].values()),
          sum(len(r["extra"]) for r in output["sessions"].values()), "additional minutes")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--start", type=date.fromisoformat, required=True)
    cli.add_argument("--end", type=date.fromisoformat, required=True)
    build(**vars(cli.parse_args()))
