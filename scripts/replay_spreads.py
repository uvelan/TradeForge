"""Capture spread evidence for saved MT5 M1 bars, without placing orders."""
import argparse
import json
from pathlib import Path
from time import time_ns

from research_backend.app.config import MARKET_DIR
from research_backend.app.markets.contracts import canonical, digest
from research_backend.app.recording_source import terminal_feed
from research_backend.app.tick_history import _bounds, _parse


def capture(path):
    raw = json.loads(path.read_text(encoding="utf-8"))
    key = raw.pop("id")
    raw.pop("attempts", None)
    if digest(raw) != key or (raw["provider"], raw["basis"], raw["venue"]) != ("MT5", "BID", "FX"):
        raise ValueError("Expected verified MT5 minute capture")
    scale = raw["scale"]
    quotes = {}
    with terminal_feed() as (mt5, server, feed):
        if raw["source"] != "mt5:"+server:
            raise ValueError("Feed changed")
        start, end = raw["bars"][0][0], raw["bars"][-1][0]+60000
        for left in range(start, end, 3600000):
            right = min(left+3600000, end)
            a, b, offset = _bounds(feed, left, right)
            ticks = mt5.copy_ticks_range(raw["symbol"], a, b, mt5.COPY_TICKS_ALL)
            if ticks is None:
                raise RuntimeError("MT5 history unavailable")
            for tick in _parse(raw["symbol"], ticks, left, right, offset, time_ns()//1000000):
                t = tick.market_utc_ms
                quote = [t, round(tick.bid*scale), round(tick.ask*scale)]
                pair = quotes.setdefault(t-t%60000, [quote, quote])
                pair[1] = quote
    verified = []
    for t, opening, _, _, closing, _ in raw["bars"]:
        if t in quotes:
            first, last = quotes[t]
            if first[1] == opening and last[1] == closing:
                verified.append([t, first, last])
    print(raw["day"], raw["symbol"], "matched", len(verified), "of", len(raw["bars"]), flush=True)
    if not verified:
        raise ValueError("No matching opening and closing bids")
    data = dict(session=key, quotes=verified)
    folder = MARKET_DIR/"replay-spreads"
    folder.mkdir(exist_ok=True)
    dest = folder/(key+".json")
    if dest.exists():
        if json.loads(dest.read_text())["digest"] != digest(data):
            raise ValueError("Spread evidence changed")
        return
    with dest.open("x", encoding="utf-8") as f:
        f.write(canonical(dict(data, digest=digest(data))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+")
    for file in parser.parse_args().paths:
        capture(file)
