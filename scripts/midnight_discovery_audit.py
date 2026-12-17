"""Isolate extra discovery from the confirmation filter on disjoint simulated orders."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from scripts.midnight_learning import FEEDS, require
from scripts.midnight_walk_report import metrics, save


def disjoint_orders(row):
    original = [c for c in row["execution"] if c["state"]!="rejected"]
    fresh = [c for c in row["forward"] if c["discovery"] and c["state"]!="rejected"]
    combined = sorted(original+fresh,key=lambda c:c["decision"])
    free = 0
    for c in combined:
        require(c["decision"]>free and c["state"] in ("closed","unfilled")
                and any(e["state"]=="order" for e in c["execution"])
                and all(g=="PASS" for g in c["gates"].values()),
                "Overlapping, unresolved or unapproved order. Simulate a joint timeline instead.")
        free=c["execution"][-1]["at"]
    return combined


def summarize(root):
    output=[]
    for broker in FEEDS:
        data=(root/broker/"historical.jsonl").read_bytes()
        receipt=json.loads((root/broker/"receipt.json").read_bytes())
        require(sha256(data).hexdigest()==receipt["sha256"],"Ledger changed")
        sessions=[json.loads(line) for line in data.splitlines()]
        for symbol in ("AUDUSD","GBPUSD"):
            orders=[c for r in sessions if r["symbol"]==symbol for c in disjoint_orders(r)]
            row=metrics(orders)
            row.pop("candidates")
            output.append(dict(broker=broker,symbol=symbol,**row))
    save(root/"discovery-only.csv",output)
    print({k:sum(r[k] for r in output) for k in ("admitted","closed","wins","losses","net_R")})


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    summarize(cli.parse_args().root)
