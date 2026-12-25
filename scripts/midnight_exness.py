"""Build a separate Midnight archive from Exness standard monthly bid/ask ZIPs."""
import argparse
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as csv
import pyarrow.parquet as pq

from scripts.midnight_archive import SYMBOLS, days

FEED = "exness:standard"
DAY = timedelta(days=1)
MAX_XAU_CSV_BYTES = 1_000_000_000
MAX_FX_CSV_BYTES = 500_000_000


class _BoundedStream(io.RawIOBase):
    """Enforce a hard cap on actual decompressed bytes read from a ZIP member."""

    def __init__(self, stream, limit):
        if limit < 0:
            raise ValueError("Size limit must be non-negative")
        self._stream = stream
        self._limit = limit
        self._total = 0

    def readable(self):
        return True

    def readinto(self, buffer):
        if self._total > self._limit:
            raise ValueError("Exness CSV decompression exceeds size limit")
        remaining = self._limit - self._total
        view = memoryview(buffer).cast("B")
        if not view:
            return 0
        chunk = self._stream.read(min(len(view), remaining + 1))
        self._total += len(chunk)
        if self._total > self._limit:
            raise ValueError("Exness CSV decompression exceeds size limit")
        n = len(chunk)
        view[:n] = chunk
        return n

    def read(self, size=-1):
        if self._total > self._limit:
            raise ValueError("Exness CSV decompression exceeds size limit")
        remaining = self._limit - self._total
        if size is None or size < 0:
            chunk = self._stream.read(remaining + 1)
        elif size == 0:
            return b""
        else:
            chunk = self._stream.read(min(size, remaining + 1))
        self._total += len(chunk)
        if self._total > self._limit:
            raise ValueError("Exness CSV decompression exceeds size limit")
        return chunk

    def close(self):
        if not self.closed:
            try:
                stream = getattr(self, "_stream", None)
                if stream is not None:
                    stream.close()
            finally:
                super().close()


def millis(day):
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 1000


def month_ticks(path, symbol, first, *, supported=None, max_bytes=None):
    if symbol not in (supported or (*SYMBOLS, "EURUSD")) or first.day != 1:
        raise ValueError("Expected a supported FX symbol and the first of the month")
    name = f"Exness_{symbol}_{first:%Y_%m}.csv"
    limit = (MAX_XAU_CSV_BYTES if symbol == "XAUUSD" else MAX_FX_CSV_BYTES) if max_bytes is None else max_bytes
    with ZipFile(path) as z:
        if z.namelist() != [name] or z.getinfo(name).file_size > limit:
            raise ValueError("Unexpected Exness monthly archive")
        options = csv.ConvertOptions(column_types={"Timestamp": pa.timestamp("ms", tz="UTC"),
                                                    "Ask": pa.float64(), "Bid": pa.float64()})
        read_options = csv.ReadOptions(use_threads=False)
        with z.open(name) as stream, _BoundedStream(stream, limit) as bounded:
            tab = csv.read_csv(bounded, read_options=read_options, convert_options=options)
    if tab.column_names != ["Exness", "Symbol", "Timestamp", "Bid", "Ask"] or not tab.num_rows:
        raise ValueError("Invalid Exness schema or empty month")
    if any(c.null_count for c in tab.columns) or not pc.all(pc.equal(tab["Symbol"], symbol)).as_py() or not (
            pc.all(pc.equal(tab["Exness"], "exness")).as_py()):
        raise ValueError("Incomplete row or mixed feed")
    ms = tab["Timestamp"].cast(pa.int64()).to_numpy()
    next_month = (first + 31 * DAY).replace(day=1)
    if ms[0] < millis(first) or ms[-1] >= millis(next_month) or np.any(ms[1:] < ms[:-1]):
        raise ValueError("Unordered ticks or wrong UTC month")
    prices = []
    for side in ("Bid", "Ask"):
        scaled = tab[side].to_numpy() * 100000
        points = np.rint(scaled)
        if not np.all(np.isfinite(scaled) & (points > 0) & (np.abs(scaled - points) < 0.000001)):
            raise ValueError("Invalid or non-point quote")
        prices.append(points.astype(np.int64))
    bid, ask = prices
    if np.any(ask < bid):
        raise ValueError("Crossed quote")
    return ms, bid, ask


def build_month(cache, out, symbol, first, start, end):
    name = f"Exness_{symbol}_{first:%Y_%m}.zip"
    path = cache / name
    digest = sha256(path.read_bytes()).hexdigest()
    url = f"https://ticks.ex2archive.com/ticks/{symbol}/{first:%Y/%m}/{name}"
    receipt = json.loads((cache / (name + ".json")).read_bytes())
    if digest != receipt["digest"] or url != receipt["url"]:
        raise ValueError("Monthly source or checksum mismatch")
    ms, bid, ask = month_ticks(path, symbol, first)
    source = dict(symbol=symbol, month=first.strftime("%Y-%m"), url=url, sha256=digest,
                  rows=len(ms), first_ms=int(ms[0]), last_ms=int(ms[-1]), retrieved=receipt["ts"])
    parts = []
    for d in days(max(start, first), min(end + DAY, (first + 31 * DAY).replace(day=1))):
        if d.weekday() == 5:
            continue
        left, right = ms.searchsorted([millis(d), millis(d + DAY)])
        row = dict(symbol=symbol, day=str(d), source_sha256=digest)
        if left == right:
            parts.append(dict(row, error="No ticks in monthly source on this UTC date"))
            continue
        file = out / f"{symbol}-{d}.parquet"
        pq.write_table(pa.table({"ms": ms[left:right], "bid": bid[left:right], "ask": ask[left:right]}),
                       file, compression="zstd")
        parts.append(dict(row, file=file.name, rows=int(right - left), sha256=sha256(file.read_bytes()).hexdigest()))
    return source, parts


def build(cache, out, start, end):
    if start > end or (out / "manifest.json").exists():
        raise ValueError("Use ordered dates and a new output archive")
    out.mkdir(parents=True, exist_ok=True)
    first_day = start - 8 * DAY
    rows, sources = [], []
    month = first_day.replace(day=1)
    while month <= end:
        for symbol in SYMBOLS:
            source, parts = build_month(cache, out, symbol, month, first_day, end)
            sources.append(source)
            rows.extend(parts)
        print(month, len(rows), flush=True)
        month = (month + 31 * DAY).replace(day=1)
    manifest = dict(feed=FEED, broker_clock="UTC", basis="bid/ask integer 1e-5",
                    available_at="historical event-time assumption, no recorded local receipt",
                    sources=sources, partitions=rows)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
    print(sum(r.get("rows", 0) for r in rows), "ticks", sum("error" in r for r in rows), "empty dates")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--start", required=True, type=date.fromisoformat)
    cli.add_argument("--end", required=True, type=date.fromisoformat)
    build(**vars(cli.parse_args()))
