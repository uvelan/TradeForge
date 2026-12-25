"""Generate synthetic GBP/USD quotes for the saved Midnight strict planning journey."""
import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from research_backend.app.midnight_market import stamp


DAY = date(2026, 6, 8)


def m3(index):
    """Bid OHLC path. The displacement bar has twice the normal tick volume."""
    if index < 20:
        return (133220, 133225, 132820 if index == 4 else 133215, 133222)
    if index < 25:
        return (133155, 133165, 133140, 133150)
    if index < 30:
        return (133120, 133126, 133100, 133110)
    if index < 35:
        return (133075, 133095, 133064, 133072)
    if index < 40:
        return (133068, 133076, 133050 if index == 37 else 133060, 133070)
    path = {
        40: (133070, 133089, 133060, 133080),
        41: (133080, 133100, 133076, 133084),
        42: (133081, 133082, 132916, 132925),
        43: (132926, 133040, 132912, 132935),
        44: (132936, 133041, 132934, 133035),
        45: (133033, 133036, 132907, 132910),
    }
    return path.get(index, (132911, 132917, 132905, 132912))


def write_fixture(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    start = stamp(DAY)
    ticks = []
    for index in range(101):
        o, h, l, c = m3(index)
        step = 2 if index == 42 else 4
        for sec in range(0, 180, step):
            bid = o if sec < 48 else h if sec < 88 else l if sec < 140 else c
            ticks.append(((start + 180 * index + sec) * 1000, bid, bid + 2))
    file = directory / "GBPUSD-2026-06-08.parquet"
    table = pa.table({name: [row[n] for row in ticks] for n, name in enumerate(("ms", "bid", "ask"))})
    pq.write_table(table, file)
    manifest = {
        "fixture": "Synthetic strict qualification for Trade Plan acceptance only",
        "feed": "mt5:MetaQuotes-Demo",
        "partitions": [{"symbol": "GBPUSD", "day": str(DAY), "file": file.name,
                        "rows": len(ticks), "sha256": sha256(file.read_bytes()).hexdigest()}],
    }
    path = directory / "manifest.json"
    path.write_bytes((json.dumps(manifest, indent=2) + "\n").encode())
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(write_fixture(parser.parse_args().directory))
