"""Extract one inspectable case from the frozen source files on the owner's machine."""
import argparse
from datetime import date
import json
from pathlib import Path

from .midnight_backtest import ROOT, RULES
from research_backend.app.midnight_market import Market, aggregate, stamp


def extract(case_id,data):
    evidence=ROOT/"docs/midnight-fvg"
    with (evidence/"run-v1/candidates.jsonl").open() as f:
        case=next((c for line in f if (c:=json.loads(line))["id"]==case_id),None)
    if not case:
        raise ValueError("Unknown case ID in this frozen experiment")
    market=Market(data,json.loads((evidence/"manifest.json").read_text()),case["symbol"])
    d=date.fromisoformat(case["day"])
    q,minutes,_=market.session(d)
    at=case.get("decision",case["arm"])
    bars={}
    for step in (60,180,900):
        bars[str(step)]=[b.record() for t in range(stamp(d),at-step+1,step) if (b:=aggregate(minutes,t,step))]
    def quote(index):
        ms,bid,ask=map(int,q[index])
        return dict(row=index,ms=ms,bid=bid,ask=ask)
    lo,hi=q[:,0].searchsorted([(at-1)*1000,at*1000+1])
    refs={e["quote"]["row"] for e in case["events"] if "quote" in e}
    if case.get("retest"):
        refs.add(case["retest"]["quote"]["row"])
    return dict(case=case,rules=json.loads(RULES.read_text()),source=market.parts[case["day"]],
                predecision_bars=bars,decision_quotes=[quote(i) for i in range(lo,hi)],
                execution_quotes_with_neighbors=[quote(i) for i in sorted({j for r in refs for j in (r-1,r,r+1) if 0<=j<len(q)})])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case")
    parser.add_argument("--data",required=True,type=Path)
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    with args.output.open("x",encoding="utf-8") as f:
        json.dump(extract(args.case,args.data),f,indent=2,allow_nan=False)
