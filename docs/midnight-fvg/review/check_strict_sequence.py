"""Artificial OHLC and ticks test strict trigger count without borrowing historical dates or outcomes."""
import argparse
import json
import sys
from datetime import date
from pathlib import Path
import numpy as np


def main():
    p=argparse.ArgumentParser()
    p.add_argument("repo",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    sys.path.insert(0,str(a.repo.resolve()))
    from research_backend.app.midnight_detector import detect
    from research_backend.app.midnight_market import Bar, stamp
    rules=json.loads((a.repo/"research_backend/app/midnight_rules.json").read_text())
    config=rules["variants"]["strict"]
    fixture_day=date(2026,2,17)
    start=stamp(fixture_day)
    cal=dict(coverage=[dict(currency=x,published=0,start=0,end=start+86400) for x in ("GBP","USD")],events=[])
    def scan(weak=False,gap=True):
        minutes={}
        quotes=[]
        # First two NY hours create rising adjacent H1 closes, two strict descending swing highs,
        # a completed bullish 15m gap and a known Asian low. Values are integer points.
        for i in range(43):
            if i<30:
                o,h,l,c=10000,10008,9990,10005
            elif i<35:
                o,h,l,c=10018,10030,10012,10025
            else:
                o,h,l,c=10047,10055,10038,10048
            if i==31:
                h=10075
            if i==36:
                h=10065
            if i==40:
                o,h,l,c=10050,10056,9980,10048
            if i==41:
                o,h,l,c=10125 if weak else 10049,10135,10048,10130
            if i==42:
                o,h,l,c=10130,10135,10100 if gap else 10054,10126
            v=100 if i==41 else 10
            for j,(mo,mh,ml,mc) in enumerate(((o,h,l,c),(c,c,c,c),(c,c,c,c))):
                t=start+i*180+j*60
                minutes[t]=Bar(t,mo,mh,ml,mc,v)
                quotes.append([t*1000,mo,mo+2])
        quotes.append([(start+43*180)*1000,10126,10128])
        cases,_=detect("GBPUSD",fixture_day,minutes,np.array(quotes),None,config,rules,"strict",start+43*180,cal)
        case=next((c for c in cases if c["branch"]=="long" and c["arm"]==start+41*180),{})
        return [e.get("reason",e["state"]) for e in case.get("events",[])],case.get("trigger_ids",[])
    results=[]
    for name,tape,expected_reason,expected_count in (
        ("independent_MSS_and_bound_FVG",scan(),"INSUFFICIENT_REWARD",2),
        ("strong_MSS_without_bound_FVG",scan(gap=False),"NO_BOUND_3M_GAP",0),
        ("weak_MSS_cannot_substitute_for_displacement",scan(weak=True),"NO_DISPLACEMENT",0)):
        events,ids=tape
        passed=bool(events and events[-1]==expected_reason and len(set(ids))==expected_count)
        results.append(dict(case=name,expected_last=expected_reason,expected_distinct_ids=expected_count,
                            events=events,ids=ids,verdict="pass" if passed else "fail"))
    print(json.dumps(results,indent=2))
    a.out.write_text(json.dumps(results,indent=2)+"\n",encoding="utf-8",newline="\n")


if __name__=="__main__":
    main()
