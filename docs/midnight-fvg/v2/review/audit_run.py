"""Audit a Midnight CLI ledger without importing TradeForge. Print a JSON report."""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from hashlib import sha256
import json
from math import isclose
from pathlib import Path

import pyarrow.parquet as parquet


def read_rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def aggregate(rows):
    returns = []
    orders = fills = 0
    for row in rows:
        for event in row["events"]:
            orders += event["state"] == "order"
            fills += event["state"] == "filled"
            if event["state"] == "closed":
                returns.append((event["ms"], row["id"], event["net_R"]))
    profits = losses = equity = peak = drawdown = 0
    for _, _, r in sorted(returns):
        profits += max(r, 0)
        losses -= min(r, 0)
        equity += r
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return dict(orders=orders, fills=fills, closed=len(returns), candidates=len(rows),
                aggregate_net_R=equity if returns else None, mean_net_R=equity/len(returns) if returns else None,
                profit_factor=profits/losses if losses else None, max_drawdown_R=drawdown if returns else None)


def check_partition(path, rows, errors):
    digest = sha256(path.read_bytes()).hexdigest()
    columns = parquet.read_table(path, columns=["ms", "bid", "ask"]).to_pydict()
    stamps = columns["ms"]
    if any(b < a for a, b in zip(stamps, stamps[1:])):
        errors.append([path.name, "raw timestamp order"])
    audited = 0
    for row in rows:
        events = {e["state"]: e for e in row["events"]}
        if "filled" not in events:
            continue
        audited += 1
        case = row["id"]
        def check(condition, message):
            if not condition:
                errors.append([case, message])
        check(digest == row["partition"], "partition digest")
        long = row["branch"] == "long"
        sign = 1 if long else -1
        entry_side, exit_side = ("ask", "bid") if long else ("bid", "ask")
        order = events["order"]
        fill = events["filled"]
        i = fill["quote"]["row"]
        for state, side in (("filled",entry_side), ("closed",exit_side)):
            if state not in events:
                continue
            e = events[state]
            j = e["quote"]["row"]
            check(e["side"] == side and stamps[j] == e["ms"] and
                  all(columns[k][j] == e["quote"][k] for k in columns), state + " raw row/side")
        start = bisect_left(stamps, order["ms"])
        check(order["ms"] >= row["decision"]*1000+1, "activation")
        first = next((j for j in range(start,i+1)
                      if sign*(columns[entry_side][j]-order["entry"]) <= 0),None)
        check(first == i and fill["price"] == order["entry"], "first executable fill")
        if "closed" in events:
            end = events["closed"]
            j = end["quote"]["row"]
            check(j >= i, "exit precedes fill ordinal")
            last = columns[exit_side][j]
            if end["reason"] in ("STOP","TARGET"):
                check(all(sign*(x-order["stop"])>0 and sign*(x-order["target"])<0
                          for x in columns[exit_side][i+1:j]), "earlier stop or target")
                trigger = order["stop"] if end["reason"]=="STOP" else order["target"]
                check((sign*(last-trigger)<=0 if end["reason"]=="STOP" else sign*(last-trigger)>=0),
                      "exit trigger")
            price = order["target"] if end["reason"]=="TARGET" else last
            check(end["price"] == price, "exit price")
            if not end.get("fee_usd") and not end.get("extra_slippage_points"):
                risk = abs(order["entry"]-order["stop"])
                check(isclose(end["net_R"],sign*(price-order["entry"])/risk,abs_tol=1e-12), "net R")
    return audited


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("quotes",type=Path)
    args=parser.parse_args()
    rows=read_rows(args.run/"candidates.jsonl")
    sessions=read_rows(args.run/"sessions.jsonl")
    groups=defaultdict(list)
    partitions=defaultdict(list)
    split=defaultdict(list)
    for row in rows:
        groups[tuple(row[k] for k in ("variant","symbol","branch","split"))].append(row)
        split[(row["variant"],row["split"])].append(row)
        if any(e["state"]=="filled" for e in row["events"]):
            partitions[f"{row['symbol']}-{row['day']}.parquet"].append(row)
    errors=[]
    for observed in json.loads((args.run/"metrics.json").read_text()):
        key=tuple(observed[k] for k in ("variant","symbol","branch","split"))
        expected=aggregate(groups[key])
        for field,value in expected.items():
            actual=observed[field]
            if value is None or actual is None:
                if value != actual:
                    errors.append([key,field,value,actual])
            elif not isclose(value,actual,abs_tol=1e-10):
                errors.append([key,field,value,actual])
    fills=sum(check_partition(args.quotes/name, group, errors) for name,group in partitions.items())
    print(json.dumps(dict(unique_pair_sessions=len({(s["symbol"],s["day"]) for s in sessions}),
                          strict_blockers=Counter(r["first_blocker"] for r in rows if r["variant"]=="strict"),
                          totals={str(k):aggregate(v) for k,v in sorted(split.items())},
                          verified_fills=fills,partitions_checked=len(partitions),discrepancies=errors),indent=2))
    return bool(errors)


if __name__=="__main__":
    raise SystemExit(main())

