"""Pair the CRT chart with the HW-10/11 peer on the same broker clock."""
from hashlib import sha256
import json

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .indicators import Bar as SwingBar
from .midnight_history import DEMO
from .midnight_market import Bar
from .smt import detect_smt

PEERS = {"GBPUSD": "EURUSD", "AUDUSD": "NZDUSD", "EURUSD": "GBPUSD", "NZDUSD": "AUDUSD"}
RULES = dict(period=2, alignment_bars=2, tolerance_bps=0.5, confirmation_bars=1,
             relationship="POSITIVE")


def candles(root, symbol, files, step):
    raw = (root / f"{symbol}.parquet").read_bytes()
    if sha256(raw).hexdigest() != files[symbol]["sha256"]:
        raise ValueError(f"Invalid {symbol} candle checksum")
    tab = pq.read_table(pa.BufferReader(raw), columns=list("tohlcv"))
    if (len(tab) != files[symbol]["rows"] or not len(tab)
            or any(col.type != pa.int64() or col.null_count for col in tab.columns)):
        raise ValueError("Invalid M15 reference schema")
    t, o, h, l, c, v = (col.to_numpy() for col in tab.columns)
    if (np.any(t % 900) or np.any(np.diff(t) <= 0) or np.any(v <= 0) or np.any(l <= 0)
            or np.any(h < np.maximum(o, c)) or np.any(l > np.minimum(o, c))):
        raise ValueError("Invalid M15 reference candles")
    n = step//900
    result = {}
    for i in np.flatnonzero(t % step == 0):
        j = i+n
        if j <= len(t) and t[j-1]-t[i] == step-900:
            bar = Bar(int(t[i]), int(o[i]), int(max(h[i:j])), int(min(l[i:j])), int(c[j-1]), int(sum(v[i:j])))
            result[bar.t] = bar
    return result


def load(root, feed, symbol, step, *, start=None, end=None):
    meta = dict(symbol=PEERS[symbol], available=False, rules=RULES)
    path = root / "manifest.json"
    if feed != DEMO or not path.exists():
        return meta, {}, {}
    raw = path.read_bytes()
    data = json.loads(raw)
    if (data["feed"] != feed or data["broker_clock"] != "Europe/Helsinki"
            or data["basis"] != "M15 bid integer 1e-5"):
        raise ValueError("Incompatible SMT reference feed, clock or scale")
    peer = candles(root, PEERS[symbol], data["files"], step)
    primary = candles(root, symbol, data["files"], step)
    # A manifest can cover a different date range, or have no complete H1 bars.
    # Keep single-market studies available when there is no paired observation.
    shared = [t for t in peer if t in primary and (start is None or t >= start)
              and (end is None or t+step <= end)]
    meta.update(sha256=sha256(raw).hexdigest(), shared_bars=len(shared))
    if not shared:
        return meta, {}, {}
    meta.update(available=True, first=min(shared), last=max(shared))
    return meta, primary, peer


def swing(bar):
    return SwingBar(time=bar.t, open=bar.o, high=bar.h, low=bar.l, close=bar.c)


def check(base, prior, bars, step, reference, peer):
    """Reconstruct the common contiguous suffix as observed at the first shift."""
    decision = base["confirmed"]
    left, right = [], []
    expected = decision-step
    reason = "peer_gap"
    for bar in reversed([*prior, *(b for b in bars if b.t+step <= decision)]):
        if bar.t != expected or expected not in peer or expected not in reference:
            break
        ref = reference[expected]
        if (bar.o, bar.h, bar.l, bar.c) != (ref.o, ref.h, ref.l, ref.c):
            reason = "clock_mismatch"
            break
        left.append(swing(bar))
        right.append(swing(peer[expected]))
        expected -= step
    if expected >= base["raid"]["t"]:
        return dict(reason=reason)
    left.reverse()
    right.reverse()
    long = base["direction"] == "long"
    sweep = next((b.time for b in left if base["raid"]["t"] <= b.time < base["start"]
                  and (b.low < base["first"]["l"] if long else b.high > base["first"]["h"])), None)
    if sweep is None:
        return dict(reason="peer_gap")
    events = detect_smt(left, right, step=step, **RULES)
    for event in reversed(events):
        if (event["direction"] == ("bullish" if long else "bearish")
                and event["primary"]["current"]["time"] >= sweep
                and event["status"] == "SMT_CONFIRMED" and event["confirmed_at"] < decision):
            return dict(reason="passed", sweep=sweep, event=event)
    return dict(reason="no_prior_smt", sweep=sweep)
