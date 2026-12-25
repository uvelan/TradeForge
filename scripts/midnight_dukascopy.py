"""Build checksum-pinned Dukascopy bid/ask partitions from the monthly tick mirror."""
import argparse
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .midnight_archive import SYMBOLS, days

TICK_REPO = "expected-value/dukascopy-ticks"
BAR_REPO = "loppy03/fx-ticks-dukascopy"


def verified_files(cache, repo, symbol, first, end):
    owner = repo.split("/")[0]
    index = json.loads((cache / (owner + ".json")).read_bytes())
    if index["id"] != repo:
        raise ValueError("Unexpected broker archive")
    files = {f["rfilename"]: f for f in index["siblings"]}
    month = first.replace(day=1)
    while month <= end:
        code = symbol.lower()
        name = (f"{code[:3]}_{code[3:]}/{month:%Y_%m}.parquet" if repo == TICK_REPO else
                f"{code}/1min/{month:%Y-%m}.parquet")
        meta = files[name]
        path = cache / owner / name
        digest = sha256(path.read_bytes()).hexdigest()
        if digest != meta["lfs"]["sha256"]:
            raise ValueError(f"Incorrect SHA-256 for {name}")
        url = f"https://huggingface.co/datasets/{repo}/resolve/{index['sha']}/{name}"
        yield month, path, dict(symbol=symbol, month=month.strftime("%Y-%m"), sha256=digest, url=url)
        month = (month + timedelta(days=31)).replace(day=1)


def midnight(day):
    return int(datetime.combine(day, datetime.min.time(), UTC).timestamp()) * 1000


def points(values):
    raw = values.to_numpy() * 100000
    scaled = np.rint(raw)
    if not np.all(np.isfinite(raw) & (scaled > 0) & (np.abs(raw - scaled) < 1e-6)):
        raise ValueError("Invalid five-decimal source price")
    return scaled.astype(np.int64)


def build(cache, out, start, end):
    if end < start or (out / "manifest.json").exists():
        raise ValueError("Use a new archive and ordered dates")
    out.mkdir(exist_ok=True, parents=True)
    first = start - timedelta(days=8)
    sources, rows = [], []
    for symbol in SYMBOLS:
        for month, path, source in verified_files(cache, TICK_REPO, symbol, first, end):
            t = pq.read_table(path, columns=["timestamp", "bid", "ask"])
            ms = t["timestamp"].cast(pa.timestamp("ms")).cast(pa.int64()).to_numpy()
            bid, ask = points(t["bid"]), points(t["ask"])
            limit = (month + timedelta(days=31)).replace(day=1)
            if (not len(ms) or np.any(ask < bid) or np.any(ms[1:] < ms[:-1])
                    or not midnight(month) <= ms[0] <= ms[-1] < midnight(limit)):
                raise ValueError(f"Invalid quote month {path.name}")
            sources.append(dict(source, rows=len(ms), first_ms=int(ms[0]), last_ms=int(ms[-1])))
            for day in days(max(first, month), min(end + timedelta(days=1), limit)):
                if day.weekday() == 5:
                    continue
                i, j = ms.searchsorted([midnight(day), midnight(day + timedelta(days=1))])
                row = dict(symbol=symbol, day=str(day), source_sha256=source["sha256"])
                if i == j:
                    rows.append(dict(row, error="No ticks in source"))
                    continue
                dst = out / f"{symbol}-{day}.parquet"
                pq.write_table(pa.table(dict(ms=ms[i:j], bid=bid[i:j], ask=ask[i:j])), dst, compression="zstd")
                rows.append(dict(row, file=dst.name, rows=int(j-i), sha256=sha256(dst.read_bytes()).hexdigest()))
        print(symbol, len(rows), flush=True)
    manifest = dict(feed="dukascopy:archived", broker_clock="UTC", basis="bid/ask integer 1e-5",
                    available_at="historical event time", sources=sources, partitions=rows)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
    print(sum(r.get("rows", 0) for r in rows), "ticks")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--start", type=date.fromisoformat, required=True)
    cli.add_argument("--end", type=date.fromisoformat, required=True)
    build(**vars(cli.parse_args()))
