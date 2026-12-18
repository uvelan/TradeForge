"""Capture historical M15 bid candles for CRT peer studies and clock checks."""
import argparse
from datetime import UTC, datetime
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from scripts.midnight_archive import BROKER, FEED, check_terminal, wall_label


def capture(mt, symbol, start, end):
    check_terminal(mt)
    data = mt.copy_rates_range(symbol, mt.TIMEFRAME_M15, wall_label(start), wall_label(end))
    if data is None or not len(data):
        data = mt.copy_rates_from_pos(symbol, mt.TIMEFRAME_M15, 0, 99000)
    check_terminal(mt)
    if data is None or not len(data):
        raise ValueError(f"No M15 candles for {symbol}: {mt.last_error()}")
    # The terminal encodes local broker wall times as epoch labels.
    def instant(label):
        local = datetime.fromtimestamp(int(label), UTC).replace(tzinfo=BROKER)
        if local.utcoffset() != local.replace(fold=1).utcoffset():
            raise ValueError("Ambiguous broker timestamp")
        return int(local.timestamp())

    times = np.array([instant(x) for x in data["time"]], dtype=np.int64)
    mask = (times >= start.timestamp()) & (times < end.timestamp())
    if times[0] > start.timestamp()+86400 or times[-1] < end.timestamp()-86400:
        raise ValueError(f"Incomplete M15 range for {symbol}")
    fields = dict(t=times[mask])
    for name in ("open", "high", "low", "close"):
        values = data[name][mask]*100000
        if not np.all(np.abs(values-np.rint(values)) < 1e-6):
            raise ValueError("Invalid quote scale")
        fields[name[0]] = np.rint(values).astype(np.int64)
    fields["v"] = data["tick_volume"][mask].astype(np.int64)
    return pa.table(fields)


def main():
    import MetaTrader5 as mt

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--terminal", required=True)
    args = parser.parse_args()
    if not mt.initialize(args.terminal, timeout=30000):
        raise RuntimeError(str(mt.last_error()))
    try:
        args.directory.mkdir(parents=True, exist_ok=True)
        if any(args.directory.iterdir()):
            parser.error("Use an empty directory for each capture")
        start, end = datetime(2023, 11, 1, tzinfo=UTC), datetime(2026, 12, 16, tzinfo=UTC)
        files = {}
        for symbol in ("EURUSD", "NZDUSD", "GBPUSD", "AUDUSD"):
            table = capture(mt, symbol, start, end)
            path = args.directory / f"{symbol}.parquet"
            pq.write_table(table, path, compression="zstd")
            files[symbol] = dict(rows=len(table), sha256=sha256(path.read_bytes()).hexdigest())
            print(symbol, len(table), datetime.fromtimestamp(table["t"][0].as_py(), UTC),
                  datetime.fromtimestamp(table["t"][-1].as_py(), UTC), flush=True)
        check_terminal(mt)
        manifest = dict(feed=FEED, broker_clock=BROKER.key, basis="M15 bid integer 1e-5", files=files)
        (args.directory / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
    finally:
        mt.shutdown()


if __name__ == "__main__":
    main()
