"""Generate human-readable indexes and a flat, independently sortable fill ledger."""
from collections import Counter
import csv
from datetime import datetime
from itertools import groupby
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from .midnight_backtest import ROOT

DOC=ROOT/"docs/midnight-fvg"
NY=ZoneInfo("America/New_York")
IST=ZoneInfo("Asia/Kolkata")


def clocks(t):
    return [datetime.fromtimestamp(t,z).strftime("%Y-%m-%d %H:%M:%S") for z in (NY,IST)]


def link(path):
    return "http://127.0.0.1:4180"+path


def main():
    rows=[json.loads(x) for x in (DOC/"run-v1/candidates.jsonl").read_text().splitlines()]
    charts=json.loads((DOC/"chart-index.json").read_text())
    by_id={r["id"]:r for r in charts}
    fills=[]
    for c in rows:
        filled=next((e for e in c["events"] if e["state"]=="filled"),None)
        if not filled:
            continue
        last=c["events"][-1]
        p=c["plan"]
        ny,ist=clocks(c["decision"])
        fill=filled["quote"]
        exit=last.get("quote",{})
        fills.append(dict(id=c["id"],symbol=c["symbol"],variant=c["variant"],split=c["split"],
                          direction=c["branch"],decision_ny=ny,decision_ist=ist,session=c["session"],partition=c["partition"],
                          entry=p["entry"],stop=p["stop"],target=p["target"],initial_risk_points=p["risk"],
                          breakout_ticks=c["volume"]["value"],previous_median=c["volume"]["median"],
                          fill_ms=filled["ms"],fill_side=filled["side"],fill_row=fill["row"],fill_bid=fill["bid"],fill_ask=fill["ask"],
                          exit_ms=last.get("ms"),exit_side=last.get("side"),exit_row=exit.get("row"),exit_price=last.get("price"),
                          outcome=last["reason"],net_R=last.get("net_R"),chart=by_id[c["id"]]["chart"],replay=c["replay"]))
    with (DOC/"trades.csv").open("w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=list(fills[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(fills)
    table=["# Every modeled fill","",f"{len(fills)} fills. Prices in the CSV are integer points. Divide by 100,000 for the FX price. The linked three-frame charts are captured from the Market Terminal. The replay links open the locally running PR build on its default port.","",
           "| Pair / branch | Decision in NY | Decision in IST | Exit | Net R | Chart and replay |","|---|---|---|---|---:|---|"]
    for c in sorted(fills,key=lambda x:(x["fill_ms"],x["id"])):
        table.append(f"| {c['symbol']} {c['direction']} · {c['split']} | {c['decision_ny']} | {c['decision_ist']} | {c['outcome']} | {c['net_R']:.3f} | [{c['id']}]({c['chart']}) · [Replay]({link(c['replay'])}) |")
    (DOC/"trades.md").write_text("\n".join(table)+"\n",encoding="utf-8",newline="\n")
    samples=["# Chart review sample","","Every fill has a chart in [the trade index](trades.md). These additional examples include blocked and unfilled cases and complete no-setup sessions. For June 12 the reference marks supplied no exact decision times; the session charts show the full study window.","",
             "| Case or session | Decision NY / IST | Observed state | Chart | Terminal |","|---|---|---|---|---|"]
    for r in charts:
        if r["split"] not in ("holdout","reference"):
            continue
        a,b=clocks(r["stages"][1][1])
        samples.append(f"| {r['session']} · {r['branch'] or 'session'} | {a} / {b} | {r['reason'] or r['state']} | [{r['id']}]({r['chart']}) | [Replay]({link(r['replay'])}) |")
    (DOC/"samples.md").write_text("\n".join(samples)+"\n",encoding="utf-8",newline="\n")
    for split in ("development","holdout","reference","all"):
        matches=sorted([c for c in fills if split=="all" or c["split"]==split],key=lambda x:(x["exit_ms"],x["id"]))
        rs=[c["net_R"] for c in matches]
        bal=peak=dd=0
        for r in rs:
            bal+=r
            peak=max(peak,bal)
            dd=max(dd,peak-bal)
        print(split,len(rs),sum(x>0 for x in rs),sum(x<0 for x in rs),sum(x==0 for x in rs),round(bal,6),round(dd,6))


if __name__=="__main__":
    main()
