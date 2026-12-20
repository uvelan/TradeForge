"""Opt-in local M1 replay. No network, database writes or notification delivery."""
import argparse
from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256
import json
from pathlib import Path

import pyarrow.parquet as pq

from research_backend.app.recording_watch import Rule, evaluate


def patterns(window):
    # Express every pattern in terms of an upward move, then reflect the price axis.
    expected = {}
    for sign, label in ((1, "UP"), (-1, "DOWN")):
        def orient(bar):
            o, c, h, l = (sign*round(bar[k]*100000) for k in ("open","close","high","low"))
            return o, c, max(h,l), min(h,l)
        (_, _, high, low), (o, c, h, l), (start, end, top, bottom) = map(orient, window[-3:])
        tests = {
            "RECLAIM": bottom < l < end < h and top <= h,
            "ENGULF": start < c < o < end,
            "INSIDE_BREAK": low < l and h < high < end,
            "BREAK_RETEST": min(c,end) > high and low < bottom <= high,
            "SWEEP_SHIFT": l < low < c and h <= high < end and c < high,
        }
        for kind, match in tests.items():
            if match:
                expected[kind] = label
            else:
                expected.setdefault(kind, None)
    return expected


def verify(folder, side):
    records = {}
    files = list(folder.glob("candles/year=*/month=*/timeframe=M1/part-*.parquet"))
    for path in files:
        identity = ["DUKASCOPY",folder.parent.name.removeprefix("feed="),folder.name.removeprefix("symbol="),
                    "candles","M1",side.upper(),sha256(path.read_bytes()).hexdigest(),1]
        if path.stem != "part-"+sha256(json.dumps(identity).encode()).hexdigest():
            raise ValueError(f"Unexpected checksum for {path}")
        for row in pq.ParquetFile(path).read().to_pylist():
            if row["time"] % 60:
                raise ValueError("Observations off the UTC minute grid")
            if records.setdefault(row["time"],row) != row:
                raise ValueError(f"Conflicting observations at {row['time']}")
    prices = [records[t] for t in sorted(records)]
    if not prices:
        raise ValueError(f"No M1 history in {folder}")
    level = prices[0]["close"]
    settings = dict(BREAKOUT={"lookback":10}, SMA_CROSS={}, FVG={}, LEVEL_CROSS={"level":level},
                    RECLAIM={}, ENGULF={}, INSIDE_BREAK={}, BREAK_RETEST={}, SWEEP_SHIFT={})
    rules = [Rule(name=kind,kind=kind,side=side,**params) for kind,params in settings.items()]
    hits = Counter()
    bars = [{"open_ms":p["time"]*1000,side:p} for p in prices]
    contiguous = 0
    for i in range(10,len(bars)):
        window = prices[i-10:i+1]
        if window[-1]["time"]-window[0]["time"] != 600:
            continue
        contiguous += 1
        closes = [round(p["close"]*100000) for p in window]
        def direction(a,b):
            return "UP" if a<=0<b else "DOWN" if a>=0>b else None
        before = 2*sum(closes[-6:-1])-sum(closes[:-1])
        after = 2*sum(closes[-5:])-sum(closes[1:])
        latest = window[-1]
        reference = {
            **patterns(window),
            "SMA_CROSS":direction(before,after),
            "LEVEL_CROSS":direction(window[-2]["close"]-level,latest["close"]-level),
            "BREAKOUT":("UP" if all(latest["close"]>p["high"] for p in window[:-1]) else
                        "DOWN" if all(latest["close"]<p["low"] for p in window[:-1]) else None),
            "FVG":("UP" if window[-3]["high"]<latest["low"] else
                   "DOWN" if window[-3]["low"]>latest["high"] else None),
        }
        for rule in rules:
            result = evaluate(rule,bars[i+1-rule.width:i+1])
            actual = result[0] if result else None
            if actual != reference[rule.kind]:
                raise ValueError((latest["time"],rule.kind,actual,reference[rule.kind]))
            hits[rule.kind] += int(bool(result))
    if not contiguous:
        raise ValueError("No consecutive M1 windows")
    return dict(symbol=folder.name,side=side,files=len(files),bars=len(bars),windows=contiguous,
                first=datetime.fromtimestamp(prices[0]["time"],UTC).isoformat(),
                last=datetime.fromtimestamp(prices[-1]["time"],UTC).isoformat(),hits=hits)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    args = parser.parse_args()
    for side,feed in (("bid","dukascopy-web-m1-v1"),("ask","dukascopy-web-ask-m1-v1")):
        for pair in ("EURUSD","GBPUSD"):
            print(json.dumps(verify(args.root/("feed="+feed)/("symbol="+pair),side)))
