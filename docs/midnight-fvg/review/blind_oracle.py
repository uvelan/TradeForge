"""Independent reader for the 88fc97a textual protocol. No TradeForge imports."""
import argparse
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

import numpy as np
import pyarrow.parquet as pq


NY = ZoneInfo("America/New_York")
SIDES = ("short", "long")
FILE_DIR = Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bars(t, bid, base, minutes):
    result = []
    for i in range(300 // minutes):
        start = base + i * minutes * 60000
        splits = np.searchsorted(t, np.arange(start, start + (minutes + 1) * 60000, 60000))
        if min(np.diff(splits)) == 0:
            result.append(None)
            continue
        a, b = map(int, (splits[0], splits[-1]))
        prices = bid[a:b]
        result.append(dict(time=start // 1000, open=int(prices[0]), high=int(prices.max()),
                           low=int(prices.min()), close=int(prices[-1]), volume=b-a))
    return result


def gap(triple, side):
    a, b, c = triple
    if side == "long":
        lo, hi = a["high"], c["low"]
    else:
        lo, hi = c["high"], a["low"]
    if hi > lo:
        return {"lower": lo, "upper": hi, "sources": [x["time"] for x in triple]}


def tick(t, bid, ask, i):
    return dict(ms=int(t[i]), ordinal=int(i), bid=int(bid[i]), ask=int(ask[i]))


def execute(case, t, bid, ask, cutoff):
    e, s, target = (case[k] for k in ("entry", "stop", "target"))
    long = case["side"] == "long"
    start = int(np.searchsorted(t, case["decision"] * 1000 + 1))
    finish = int(np.searchsorted(t, cutoff))
    filled = False
    for i in range(start, min(len(t), finish + 1)):
        q = tick(t, bid, ask, i)
        if i and t[i] - t[i-1] > 60000:
            case.update(outcome="unresolved_gap", end_ms=q["ms"])
            return
        if i >= finish and (t[i]-cutoff > 5000 or not filled):
            case.update(outcome="unresolved_end" if filled else "expired_unfilled", end_ms=cutoff)
            return
        if not filled:
            if (q["ask"] <= e if long else q["bid"] >= e):
                filled = True
                case["fill"] = q
            else:
                continue
        price = q["bid"] if long else q["ask"]
        if (price <= s if long else price >= s):
            why = "stop"
        elif (price >= target if long else price <= target):
            price, why = target, "target"
        elif i >= finish:
            why = "time"
        else:
            continue
        case.update(outcome=why, exit=q, exit_price=price, end_ms=q["ms"],
                    net_r=(price-e)*(1 if long else -1)/abs(s-e))
        return
    case.update(outcome="unresolved_end" if filled else "unresolved_pending", end_ms=cutoff)


def day(pair, day_date, split, path, file_sha):
    start = datetime.combine(day_date, datetime.min.time(), NY)
    base = int(start.timestamp()*1000)
    out = dict(pair=pair, date=str(day_date), split=split, file=path.name,
               file_sha256=file_sha, midnight_ms=base, strict="blocked_missing_calendar",
               baseline=[], strict_scan_count=0)
    if not path.exists():
        out["coverage"] = "missing_file"
        return out
    quotes = pq.read_table(path)
    t, bid, ask = [quotes[k].to_numpy() for k in ("ms", "bid", "ask")]
    if np.any(np.diff(t)<0) or np.any(ask<bid):
        raise ValueError(f"malformed quotes: {path}")
    candles, higher = bars(t,bid,base,3), bars(t,bid,base,15)
    n = next((i for i,b in enumerate(candles) if b is None),len(candles))
    out.update(complete_prefix=n, coverage="complete" if n==100 else "interrupted",
               midnight_bid=candles[0]["open"] if n else None)
    active = dict.fromkeys(SIDES)
    zones, lows, highs = [], [], []
    busy_until = -1
    for i,b in enumerate(candles[:n]):
        # A 15m gap is first visible at the start of the next 3m bar.
        if i % 5 == 0 and i >= 15:
            g = gap(higher[i//5-3:i//5],"short")
            if g:
                zones.append(g)
        intersections = [g for g in zones if b["high"]>=g["lower"] and b["low"]<=g["upper"]]
        for g in intersections:
            zones.remove(g)
        if i >= 5:
            pivot = i-3
            p = candles[pivot]
            others = candles[pivot-2:pivot]+candles[pivot+1:pivot+3]
            for key, dest, func, sign in (("low",lows,min,-1),("high",highs,max,1)):
                if sign*p[key] > sign*func(c[key] for c in others):
                    dest.append((pivot,p[key]))
        if i < 40:
            continue
        out["strict_scan_count"] += 1
        decision = b["time"]+180
        for side in SIDES:
            long = side=="long"
            candidate = active[side]
            if candidate:
                s, level = candidate["stop"], candidate["swing_level"]
                stop_hit = b["low"]<s if long else b["high"]>s
                crossed = b["close"]>level if long else b["close"]<level
                if "mss" not in candidate:
                    if stop_hit:
                        candidate.update(status="ambiguous" if crossed else "invalidated", resolution=decision)
                        active[side] = None
                    elif crossed:
                        history = candles[i-20:i]
                        candidate.update(mss=decision, mss_source=b, volume=b["volume"],
                                         volume_median=median(c["volume"] for c in history))
                        if b["volume"] <= candidate["volume_median"]:
                            candidate.update(status="rejected_volume", resolution=decision)
                            active[side] = None
                if active[side] and "mss" in candidate:
                    g = gap(candles[i-2:i+1],side)
                    middle = candles[i-1]
                    directional = middle["close"]>middle["open"] if long else middle["close"]<middle["open"]
                    if g and directional:
                        entry = g["upper" if long else "lower"]
                        risk = (entry-s) if long else (s-entry)
                        candidate.update(entry_gap=g, entry=entry, decision=decision, resolution=decision,
                                         target=entry+(1 if long else -1)*2*risk)
                        if risk<=0:
                            candidate["status"]="rejected_risk"
                        elif decision*1000>=base+18000000:
                            candidate["status"]="expired"
                        elif decision*1000+1<=busy_until:
                            candidate["status"]="blocked_concurrency"
                        else:
                            candidate["status"]="order"
                            execute(candidate,t,bid,ask,base+18000000)
                            busy_until=candidate["end_ms"]
                        active[side] = None
                    elif decision>candidate["mss"]:
                        candidate.update(status="rejected_gap", resolution=decision)
                        active[side] = None
            # One terminal event may release a branch for a distinct setup at this close.
            if active[side]:
                continue
            if long:
                if len(highs)<2 or highs[-1][1]>=highs[-2][1]:
                    continue
                if b["low"]>=min(c["low"] for c in candles[:i]) or b["low"]>=candles[0]["open"]:
                    continue
                pivot,level = highs[-1]
                stop = b["low"]
                arm_gap = next((g for g in reversed(zones) if g["lower"]>b["close"]),None)
            else:
                eligible = [g for g in intersections if candles[i-1]["close"]<g["lower"]]
                if not (lows and eligible):
                    continue
                arm_gap = eligible[-1]
                pivot,level = lows[-1]
                stop = max(c["high"] for c in candles[pivot:i+1])
            candidate = dict(side=side, arm=decision, arm_source=b, swing_source=candles[pivot]["time"],
                             swing_visible=candles[pivot+2]["time"]+180, swing_level=level, stop=stop,
                             context=arm_gap, status="armed")
            active[side]=candidate
            out["baseline"].append(candidate)
    for c in active.values():
        if c:
            c.update(status="expired" if n==100 else "coverage_lost",
                     resolution=base//1000+n*180)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("data",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    manifest=json.loads((args.data/"manifest.json").read_text())
    assert manifest["feed"]=="mt5:MetaQuotes-Demo"
    parts={p["file"]:p for p in manifest["partitions"]}
    d=date(2025,12,1)
    dates=[]
    while d<date(2026,12,1):
        if d.weekday()<5:
            dates.append(d)
        d+=timedelta(days=1)
    split_index=len(dates)-(len(dates)+3)//4
    with args.output.open("x",encoding="utf-8",newline="\n") as f:
        for i,d in enumerate(dates):
            split="reference" if str(d)=="2026-06-12" else "holdout" if i>=split_index else "development"
            for pair in ("AUDUSD","GBPUSD"):
                path=args.data/f"{pair}-{d}.parquet"
                file_sha=digest(path) if path.exists() else None
                assert file_sha==parts.get(path.name,{}).get("sha256")
                row=day(pair,d,split,path,file_sha)
                f.write(json.dumps(row,separators=(",",":"),sort_keys=True)+"\n")


if __name__=="__main__":
    main()
