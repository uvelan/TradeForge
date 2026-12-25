"""Check prior FX day coverage directly against pinned UTC ticks from two Midnight runs."""
import argparse
from collections import Counter
import csv
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pyarrow.parquet as pq

NY = ZoneInfo("America/New_York")


def previous_window(day):
    # Monday uses Thursday evening through Friday close. Tuesday uses Sunday through Monday.
    close = day - timedelta(days=3 if day.weekday() == 0 else 1)
    opening = close - timedelta(days=1)
    edges = [int(datetime(d.year, d.month, d.day, 17, tzinfo=NY).timestamp()) // 60
             for d in (opening, close)]
    if edges[1] - edges[0] != 1440:
        raise ValueError("Unexpected length of weekday FX window")
    return opening, close, edges[0]


def clock(index):
    return f"{(17 + index // 60) % 24:02}:{index % 60:02}"


def diagnose(offsets):
    """Minute offsets may include ticks before and after the half-open FX day."""
    absent = np.ones(1440, dtype=bool)
    absent[offsets[(offsets >= 0) & (offsets < 1440)]] = False
    gaps = np.flatnonzero(absent[5:]) + 5
    runs = np.split(gaps, np.flatnonzero(np.diff(gaps) != 1) + 1) if len(gaps) else []
    return dict(complete=not len(gaps), omitted_opening=int(absent[:5].sum()),
                missing=len(gaps), longest=max(map(len, runs), default=0),
                first_missing=clock(gaps[0]) if len(gaps) else "",
                missing_1705_1759=int(absent[5:60].sum()), missing_1800_1959=int(absent[60:180].sum()),
                missing_2000_1654=int(absent[180:1435].sum()), missing_1655_1659=int(absent[1435:].sum()),
                intervals=" ".join(f"{clock(r[0])}/{len(r)}" for r in runs))


def inspect(archive, run):
    def verified(file, digest):
        raw = file.read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError(f"Hash mismatch for {file.name}")
        return raw

    receipt = json.loads((run / "receipt.json").read_bytes())
    pin = receipt["pins"]["strict"]
    manifest = json.loads(verified(archive / "manifest.json", pin["quote_manifest_sha256"]))
    if manifest["feed"] != receipt["feed"] or pin.get("previous_fx_day") != "ny-1700-first-five-observed":
        raise ValueError("Broker or prior-day policy mismatch")
    parts = {(p["symbol"], p["day"]): p for p in manifest["partitions"]}

    @lru_cache(maxsize=6)
    def timestamps(symbol, day):
        p = parts[(symbol, str(day))]
        if "error" in p:
            return np.array([], dtype=np.int64)
        if Path(p["file"]).name != p["file"]:
            raise ValueError("Expected a local day file")
        path = archive / p["file"]
        verified(path, p["sha256"])
        ms = pq.read_table(path, columns=["ms"])["ms"].to_numpy()
        start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 1000
        if len(ms) != p["rows"] or np.any(ms[1:] < ms[:-1]) or (
                len(ms) and not start <= ms[0] <= ms[-1] < start + 86400000):
            raise ValueError("Invalid UTC tick partition")
        return np.unique(ms // 60000)

    raw = verified(run / "sessions.jsonl", receipt["outputs"]["sessions.jsonl"])
    result = {}
    for line in raw.splitlines():
        r = json.loads(line)
        if r["variant"] != "strict":
            continue
        symbol, day = r["symbol"], date.fromisoformat(r["day"])
        opening, close, start = previous_window(day)
        offsets = np.concatenate([timestamps(symbol, d) for d in (opening, close)]) - start
        check = diagnose(offsets)
        if check["complete"] != (r["previous_fx_day"] is not None):
            raise ValueError(f"Previous day mismatch on {symbol} {day}")
        result[symbol, day] = dict(feed=manifest["feed"], symbol=symbol, day=day, opening=opening,
                                  close=close, quotes=r["complete"], unknown_seconds=r["unknown_seconds"], **check)
    return pin, result


def audit(first, second, first_run, second_run, output):
    pin, a = inspect(first, first_run)
    other, b = inspect(second, second_run)
    if (not a or a.keys() != b.keys() or pin["quote_manifest_sha256"] == other["quote_manifest_sha256"]
            or not pin["calendar_sha256"] or pin["calendar_sha256"] != other["calendar_sha256"]
            or pin["rules_sha256"] != other["rules_sha256"]):
        raise ValueError("Expected distinct quote archives and matching periods, rules and calendar")
    counts = Counter()
    with output.open("w", newline="", encoding="utf8") as file:
        writer = csv.DictWriter(file, fieldnames=[*next(iter(a.values())), "matched"])
        writer.writeheader()
        for key, left in a.items():
            right = b[key]
            if left["feed"] == right["feed"] or left["unknown_seconds"] != right["unknown_seconds"]:
                raise ValueError("Broker or calendar status mismatch")
            matched = left["quotes"] and right["quotes"] and left["unknown_seconds"] == 0
            if matched:
                counts[left["complete"], right["complete"]] += 1
            for row in (left, right):
                writer.writerow(dict(row, matched=matched))
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("first", "second", "first_run", "second_run", "output"):
        parser.add_argument(name, type=Path)
    print(audit(**vars(parser.parse_args())))
