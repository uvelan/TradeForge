"""Synthetic gate audit. These quotes are fixtures and never enter the historical sample."""
import argparse
import json
import sys
from pathlib import Path
import numpy as np


def main():
    p=argparse.ArgumentParser()
    p.add_argument("repo",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    sys.path.insert(0,str(a.repo.resolve()))
    from research_backend.app.midnight_policy import calendar_gate, impulse, plan, position_size
    from research_backend.app.midnight_market import Bar
    from research_backend.app.midnight_detector import strict_arm
    from research_backend.app.midnight_execution import simulate
    rules=json.loads((a.repo/"research_backend/app/midnight_rules.json").read_text())
    cfg=rules["variants"]["strict"]
    when=10800
    cal={"coverage":[dict(currency=k,published=0,start=0,end=100000) for k in ("GBP","USD")],"events":[]}
    results=[]
    def check(name,expected,actual):
        results.append(dict(name=name,expected=expected,actual=actual,verdict="pass" if expected==actual else "fail"))
    def gates(bias="long",bar=None,quote=None,reaction=True):
        c={}
        b=bar or Bar(when,10000,10035,9980,10030,100)
        prior=Bar(when-180,10000,10020,9990,10010,100)
        z=[dict(lo=9988,hi=10000,side="long")] if reaction else []
        return strict_arm(c,"long",b,prior,{"asian_low":9990},bias,z,
            quote or dict(age_ms=0,spread=5),"PASS",cfg)
    check("strict_arm_valid","PASS",gates())
    check("missing_htf","MISSING_OR_CONFLICTING_BIAS",gates(bias=None))
    check("absent_sweep","NO_SWEEP",gates(bar=Bar(when,10000,10035,9990,10030,100)))
    check("missing_reaction","NO_15M_REACTION",gates(reaction=False))
    check("16_point_spread","STALE_OR_WIDE_QUOTE",gates(quote=dict(age_ms=0,spread=16)))
    check("stale_scan_quote","STALE_OR_WIDE_QUOTE",gates(quote=dict(age_ms=5001,spread=5)))
    check("unknown_calendar","UNKNOWN_CALENDAR",calendar_gate(None,["GBP","USD"],when,30))
    high=dict(currency="GBP",impact="high",published=when,at=when+1800)
    check("news_inclusive_30min","NEWS_BLACKOUT",calendar_gate(dict(cal,events=[high]),["GBP","USD"],when,30))
    check("news_unpublished","PASS",calendar_gate(dict(cal,events=[dict(high,published=when+1)]),["GBP","USD"],when,30))
    history=[Bar(0,100,125,95,110,100)]*20
    check("weak_displacement",False,impulse(Bar(when,110,120,108,113,100),history,cfg)["passed"])
    check("strong_displacement",True,impulse(Bar(when,125,160,120,155,100),history,cfg)["passed"])
    check("risk_rounding",102000,position_size(49,cfg)["units"])
    check("rounded_risk_usd",49.98,position_size(49,cfg)["risk_usd"])
    check("oversized_stop","STOP_TOO_FAR",plan("long",10000,9804,{"swing_high":11000},cfg,2)[1])
    check("exact_stop_and_rr_threshold","PASS",plan("long",10000,9805,{"swing_high":10300},cfg,2)[1])
    check("inadequate_target","INSUFFICIENT_REWARD",plan("long",10000,9805,{"swing_high":10299},cfg,2)[1])
    check("excessive_spread_fraction","SPREAD_RISK",plan("long",10000,9965,{"swing_high":10100},cfg,11)[1])
    def run(rows,close=when+180,variant="strict"):
        q=np.array(rows,dtype=np.int64)
        c=dict(id="fixture",decision=when,branch="long",symbol="GBPUSD",
               decision_quote=dict(ms=when*1000),plan=dict(entry=10000,stop=9990,target=10020,risk=10),
               entry_gap=dict(lo=9998,hi=10000),sweep=dict(extreme=9995),events=[dict(state="qualified",at=when)])
        simulate([c],q,{},close,close+60,rules,rules["variants"][variant],cal)
        assert c["plan"]["stop"]==9990
        return [(e["state"],e.get("reason")) for e in c["events"]]
    start=when*1000
    check("exhausted_pending_target",("unfilled","EXHAUSTED_TARGET"),run([[start+1,10015,10017]])[-1])
    check("strict_pending_lost_5s_quote_gate",True,
          all(s!="filled" for s,r in run([[start+1,10007,10009],[start+6002,9998,10000],[start+6100,9988,9990]])))
    check("stop_never_widened",("closed","STOP"),run([[start+1,9999,10000],[start+5,9989,9990]])[-1])
    check("strict_5s_expiry_precedes_60s_gap",("unfilled","STALE_QUOTE"),run([[start+1,10006,10007],[start+60002,9999,10000]])[-1])
    check("baseline_60s_gap_censors",("unresolved","QUOTE_GAP"),run([[start+1,10006,10007],[start+60002,9999,10000]],variant="baseline")[-1])
    check("end_boundary_order",("unfilled","SESSION_END"),run([[start+1,9999,10000]],when)[-1])
    a.out.write_text(json.dumps(results,indent=2)+"\n",encoding="utf-8",newline="\n")
    print([r for r in results if r["verdict"]=="fail"],len(results))


if __name__=="__main__":
    main()
