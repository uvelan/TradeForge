"""Probe replay cutoffs against independent physical removal of all later quotes."""
import argparse
from collections import Counter
from datetime import date
import hashlib
import json
from pathlib import Path
import sys


def main():
    parser=argparse.ArgumentParser()
    for k in ("repo","data","run","selected","out"):
        parser.add_argument(k,type=Path)
    args=parser.parse_args()
    sys.path.insert(0,str(args.repo.resolve()))
    from scripts.midnight_backtest import evaluate
    from research_backend.app.midnight_market import Market,group_minutes,stamp

    rules=json.loads((args.repo/"research_backend/app/midnight_rules.json").read_text())
    manifest=json.loads((args.repo/"docs/midnight-fvg/manifest.json").read_text())
    candidates=[json.loads(s) for s in (args.run/"candidates.jsonl").read_text().splitlines()]
    selected=json.loads(args.selected.read_text())
    sel_ids={r["id"] for r in selected}
    dates={(r["pair"],r["day"]) for r in selected}|{(p,"2026-09-07") for p in ("GBPUSD","AUDUSD")}
    cache={symbol:Market(args.data,manifest,symbol) for symbol in rules["pairs"]}
    counts=Counter()
    partial_v_full=[]
    leaks=[]
    date_evidence=[]
    for symbol,d in sorted(dates):
        day=date.fromisoformat(d)
        full=cache[symbol]
        q,minutes,prev=full.session(day)
        datesummary={"pair":symbol,"day":d,"previous_fx_day_available":prev is not None}
        affected=[c for c in candidates if c["symbol"]==symbol and c["day"]==d]
        cutoffs={stamp(day),stamp(day)+1,stamp(day,2),stamp(day,5),stamp(day,5)+60}
        for c in affected:
            if c["id"] in sel_ids:
                for t in (c["arm"],c.get("decision",c["arm"]),c["events"][-1]["at"]):
                    cutoffs.update((t-1,t,t+1))
        for cutoff in sorted(cutoffs):
            visible=q[q[:,0]<=cutoff*1000]
            class Clipped:
                parts=full.parts
                def session(self,day):
                    return visible,group_minutes(visible[:,0],visible[:,1]),prev
            for v in ("baseline","strict"):
                split="reference" if d=="2026-06-12" else "holdout"
                ss,cc=evaluate(full,symbol,day,split,rules,v,cutoff)
                sx,cx=evaluate(Clipped(),symbol,day,split,rules,v,cutoff)
                counts["cutoff_variants"]+=1
                diff=[k for k in ss if ss[k]!=sx[k]]
                if cc!=cx:
                    diff.append("candidates")
                if diff:
                    leaks.append([symbol,d,v,cutoff,diff])
                    counts.update("leak_"+k for k in diff)
                ea={(c["id"],e.get("ms",e["at"]*1000),e["state"]) for c in cc for e in c["events"]}
                eb={(c["id"],e.get("ms",e["at"]*1000),e["state"]) for c in affected if c["variant"]==v
                    for e in c["events"] if e.get("ms",e["at"]*1000)<=cutoff*1000}
                if ea!=eb:
                    counts["batch_event_prefix_mismatch"]+=1
                    partial_v_full.append([symbol,d,v,cutoff,sorted(ea-eb),sorted(eb-ea)])
        date_evidence.append(datesummary)
    result=dict(counts=counts,dates=date_evidence,cutoff_differences=leaks,batch_projected_event_differences=partial_v_full)
    args.out.write_text(json.dumps(result,separators=(",",":"),sort_keys=True)+"\n",encoding="utf-8",newline="\n")
    print(json.dumps(counts,indent=2))


if __name__=="__main__":
    main()
