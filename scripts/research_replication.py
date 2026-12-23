"""Reconstruct a per-feed discovery register without turning an examined period into a holdout."""
import csv
import hashlib
import json
from .research_fx import ROOT


def freeze():
    path = ROOT / "summary.csv"
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = [r for r in csv.DictReader(source) if r["strategy"] == "P2"]
    results = {}
    for feed, count in [("MetaQuotes", 25), ("Exness", 22)]:
        matching = [r for r in rows if r["feed"] == feed]
        group = [r for r in matching if r["pair"] != "All"]
        total = [int(r["closed"]) for r in matching if r["pair"] == "All"]
        if (total != [count] or sum(int(r["closed"]) for r in group) != count
                or len({r["pair"] for r in group}) != len(group)):
            raise ValueError("Discovery archive changed")
        results[feed] = dict(closed=count, examined=sorted({(r["start"], r["end"]) for r in group}),
                             costs={r["pair"]: int(r["cost_points"]) for r in group},
                             eligible_for_holdout=False)
    return dict(version=1, strategy="P2", source_sha256=hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
                feeds=results, replication="Prospective only after preregistration", promotion="BLOCKED")


if __name__ == "__main__":
    print(json.dumps(freeze(), sort_keys=True))
