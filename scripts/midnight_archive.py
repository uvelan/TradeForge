"""Export research-only quotes. Never request account identity, positions, or order access."""
import argparse
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

FEED = "mt5:MetaQuotes-Demo"
BROKER = ZoneInfo("Europe/Helsinki")
SYMBOLS = ("AUDUSD", "GBPUSD")


def wall_label(instant):
    return instant.astimezone(BROKER).replace(tzinfo=UTC)


def days(start, end):
    while start < end:
        yield start
        start += timedelta(days=1)


class FeedChanged(RuntimeError):
    """Abort the whole capture rather than marking an individual day missing."""


def check_terminal(mt):
    if (getattr(mt.account_info(), "server", None) != FEED.removeprefix("mt5:")
            or getattr(mt.terminal_info(), "connected", None) is not True):
        raise FeedChanged("This manifest requires a connected MetaQuotes-Demo history feed")


def extract(mt, symbol, day, path):
    start = datetime.combine(day, time(), UTC)
    end = start + timedelta(days=1)
    # The scan uses UTC weekdays. Sunday only supplies warm-up context. On DST
    # Sundays query the post-transition half separately to avoid clock ambiguity.
    segments = []
    for hour in (0, 6, 12, 18):
        a = start + timedelta(hours=hour)
        b = a + timedelta(hours=6)
        left, right = wall_label(a), wall_label(b)
        check_terminal(mt)
        ticks = mt.copy_ticks_range(symbol, left, right, mt.COPY_TICKS_ALL)
        check_terminal(mt)
        if ticks is None:
            raise RuntimeError(str(mt.last_error()))
        if len(ticks) == 0:
            continue
        labels = ticks["time_msc"]
        mask = (labels >= round(left.timestamp()*1000)) & (labels < round(right.timestamp()*1000))
        ticks = ticks[mask]
        offset = round((left-a).total_seconds()*1000)
        if right-b != left-a and len(ticks):
            raise ValueError("Ambiguous broker clock across DST transition")
        bid = np.rint(ticks["bid"] * 100000).astype("int64")
        ask = np.rint(ticks["ask"] * 100000).astype("int64")
        if np.any(bid <= 0) or np.any(ask < bid):
            raise ValueError("Invalid bid/ask")
        segments.append(pa.table({"ms": ticks["time_msc"] - offset, "bid": bid, "ask": ask}))
    # An empty source day belongs in the manifest as missing, never as a
    # verified quote file. Retained files still require nonempty valid ticks.
    if not any(len(segment) for segment in segments):
        raise ValueError("No MT5 ticks on this UTC date")
    quotes = pa.concat_tables(segments)
    stamps = quotes.column("ms").to_numpy()
    if np.any(stamps[1:] < stamps[:-1]):
        raise ValueError("Unordered tick stream")
    tmp = path.with_suffix(".writing")
    pq.write_table(quotes, tmp, compression="zstd", version="2.6")
    tmp.replace(path)


def main():
    import MetaTrader5 as mt
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2025,12,1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026,11,30), help="Last session, inclusive")
    args = parser.parse_args()
    if args.start > args.end:
        parser.error("Start follows end")
    args.directory.mkdir(exist_ok=True, parents=True)
    if any(args.directory.iterdir()):
        parser.error("Use an empty directory for each MT5 capture")
    if not mt.initialize(timeout=10000):
        raise RuntimeError(str(mt.last_error()))
    try:
        check_terminal(mt)
        rows = []
        for symbol in SYMBOLS:
            for day in days(args.start - timedelta(days=7), args.end + timedelta(days=1)):
                if day.weekday() == 5:
                    continue
                name = f"{symbol}-{day}.parquet"
                path = args.directory / name
                try:
                    extract(mt, symbol, day, path)
                    count = pq.read_metadata(path).num_rows
                    rows.append(dict(symbol=symbol, day=str(day), file=name, rows=count,
                                     sha256=sha256(path.read_bytes()).hexdigest()))
                except FeedChanged:
                    raise
                except (RuntimeError, ValueError) as error:
                    rows.append(dict(symbol=symbol, day=str(day), error=str(error)))
                if day.day == 1:
                    print(symbol, day, len(rows), flush=True)
        check_terminal(mt)
        manifest=dict(feed=FEED, broker_clock=BROKER.key, basis="bid/ask integer 1e-5",
                      available_at="historical event-time assumption; no recorded local receipt", partitions=rows)
        with (args.directory / "manifest.json").open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(manifest, indent=2) + "\n")
    finally:
        mt.shutdown()


if __name__ == "__main__":
    main()
