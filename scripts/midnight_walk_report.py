"""Compare paired walk-forward replays, including adverse selection and drawdown."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path

from scripts.midnight_learning import FEEDS, require


def save(path, rows):
    with path.open("w",newline="",encoding="utf-8") as f:
        table=csv.DictWriter(f,fieldnames=list(rows[0]))
        table.writeheader()
        table.writerows(rows)


def metrics(entries):
    trades = [e["net_r"] for e in entries if e["state"]=="closed"]
    equity=peak=dd=0
    for r in trades:
        equity+=r
        peak=max(peak,equity)
        dd=max(dd,peak-equity)
    return dict(candidates=len(entries),admitted=sum(e["state"]!="rejected" for e in entries),
                unfilled=sum(e["state"]=="unfilled" for e in entries),
                stale=sum(e["reason"]=="STALE_QUOTE" for e in entries),
                closed=len(trades),wins=sum(r>0 for r in trades),losses=sum(r<0 for r in trades),
                net_R=round(equity,6),max_drawdown_R=round(dd,6))


def compare(directory):
    summary,changes=[],[]
    for broker,feed in FEEDS.items():
        folder=directory/broker
        receipt=json.loads((folder/"receipt.json").read_bytes())
        data=(folder/"sessions.jsonl").read_bytes()
        require(sha256(data).hexdigest()==receipt["sha256"],"Ledger mismatch")
        require(sha256(Path("research_backend/app/midnight_neighbours.py").read_bytes()).hexdigest()
                ==receipt["learner_sha256"], "Policy changed after replay")
        rows=[json.loads(line) for line in data.splitlines()]
        for s in rows:
            require(s["feed"]==feed, "Mismatched broker")
            base={c["case"]:c for c in s["baseline"]}
            for key in ("filtered","learned"):
                candidates=s[key]
                require(len({c["decision"] for c in candidates})==len(candidates),"Duplicate cutoff")
                require(base.keys()<={c["case"] for c in candidates},"Missing setup")
                for c in candidates:
                    b=base.get(c["case"])
                    if b:
                        require(c["plan"]==b["plan"],"Modified price or risk")
                        if b["state"]=="rejected":
                            require(c["state"]=="rejected" and c["reason"]==b["reason"],"Revived rejection")
                    else:
                        require(key=="learned" and c["pattern"].startswith("pivot_"),"Unknown discovery")
                    require(c["state"] in ("closed","unfilled","rejected"),"Incomplete result")
                    if key!="learned" or (b and b["state"]==c["state"] and b["net_r"]==c["net_r"]):
                        continue
                    link=(f"/?midnight={s['symbol']}/{s['day']}/adaptive&policy=learned"
                          f"&case={c['case']}&at={c['decision']}&run={receipt['pin']['id']}")
                    changes.append(dict(broker=broker,pair=s["symbol"],day=s["day"],example=s["example"],
                        action=c["score"]["action"],pattern=c["pattern"],original=b["state"] if b else None,
                        original_r=b["net_r"] if b else None,learned=c["state"],net_r=c["net_r"],
                        reason=c["reason"],replay=link))
        for scope in ("full","excluding_examples","2025_onwards_excluding_examples"):
            for pair in ("AUDUSD","GBPUSD"):
                selected=[s for s in rows if s["symbol"]==pair and
                          (scope=="full" or not s["example"]) and
                          (not scope.startswith("2025") or s["day"]>="2025-01-01")]
                for name in ("baseline","filtered","learned"):
                    summary.append(dict(scope=scope,broker=broker,pair=pair,policy=name,sessions=len(selected),
                                        **metrics([c for s in selected for c in s[name]])))
    save(directory/"summary.csv",summary)
    save(directory/"changes.csv",changes)
    print(Counter((r["action"],r["original"],r["learned"]) for r in changes))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    compare(parser.parse_args().directory)
