"""Compare frozen blind predictions to the actual ledgers without importing the engine."""
import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


def read(path):
    return [json.loads(s) for s in path.read_text(encoding="utf-8-sig").splitlines()]


def key(pair,day,side,arm):
    return pair,day,side,arm


def event(c,s):
    return next((e for e in c["events"] if e["state"]==s), {})


def rawq(q):
    return tuple(q.get(k) for k in ("ms","bid","ask"))


def compare(b,c):
    differing=[]
    def check(name,x,y):
        if x!=y:
            differing.append([name,x,y])
    check("swing", [b["swing_source"],b["swing_visible"],b["swing_level"]],
          [c["swing"][k] for k in ("t","known","price")])
    check("extreme", b["stop"],c["extreme"])
    def zone(z,keys):
        return [z[k] for k in keys] if z else None
    check("15m_context",zone(b["context"],("lower","upper","sources")),zone(c["zone"],("lo","hi","sources")))
    check("MSS",b.get("mss"),c.get("mss",{}).get("at"))
    check("volume",b.get("volume"),c.get("volume",{}).get("value"))
    check("median",b.get("volume_median"),c.get("volume",{}).get("median"))
    check("3m_gap",zone(b.get("entry_gap"),("lower","upper","sources")),zone(c.get("entry_gap"),("lo","hi","sources")))
    check("decision",b.get("decision"),c.get("decision"))
    last=c["events"][-1]
    if event(c,"order"):
        status="order"
    elif last["state"]=="unfilled" and last.get("reason")=="PAIR_BUSY":
        status="blocked_concurrency"
    elif last["state"]=="unfilled" and last.get("reason")=="SESSION_END":
        status="expired"
    elif last["state"]=="rejected":
        status={"NO_BOUND_3M_GAP":"rejected_gap","VOLUME_NOT_ABOVE_MEDIAN":"rejected_volume"}.get(last.get("reason"),"rejected_other")
    else:
        status=last["state"]
    check("status",b["status"],status)
    if b.get("entry") is not None or c.get("plan"):
        check("levels",[b.get(k) for k in ("entry","stop","target")],[c.get("plan",{}).get(k) for k in ("entry","stop","target")])
    if b.get("fill") or event(c,"filled"):
        check("fill",rawq(b.get("fill",{})),rawq(event(c,"filled").get("quote",{})))
    if b.get("exit") or event(c,"closed"):
        check("exit",rawq(b.get("exit",{})),rawq(event(c,"closed").get("quote",{})))
        check("exit_price",b.get("exit_price"),event(c,"closed").get("price"))
        check("net_R",b.get("net_r"),event(c,"closed").get("net_R"))
    if b.get("outcome") or status=="order":
        actual={"STOP":"stop","TARGET":"target","TIME_EXIT":"time","SESSION_END":"expired_unfilled","NO_RETEST":"expired_unfilled",
                "QUOTE_GAP":"unresolved_gap"}.get(last.get("reason"),last.get("reason"))
        check("outcome",b.get("outcome"),actual)
    return differing


def metric(rows,sessions,group):
    events=[e for c in rows for e in c["events"]]
    state=Counter(e["state"] for e in events)
    exits=sorted((event(c,"closed")["ms"],c["id"],event(c,"closed")["net_R"]) for c in rows if event(c,"closed"))
    returns=[v for t,i,v in exits]
    pos=[r for r in returns if r>0]
    neg=[r for r in returns if r<0]
    peak=eq=maxdd=0
    for r in returns:
        eq+=r
        peak=max(peak,eq)
        maxdd=max(maxdd,peak-eq)
    return dict(candidates=len(rows),sessions=len(sessions),missing=sum(not s["complete"] for s in sessions),
                no_candidate_sessions=len(sessions)-len({c["day"] for c in rows}),closed=len(returns),
                wins=len(pos),losses=len(neg),breakeven=returns.count(0),aggregate_net_R=sum(returns) if returns else None,
                mean_net_R=sum(returns)/len(returns) if returns else None,profit_factor=-sum(pos)/sum(neg) if neg else None,
                max_drawdown_R=maxdd if returns else None,excluded_from_return=len(rows)-len(returns),
                final_states=dict(Counter(c["events"][-1]["state"] for c in rows)),
                blockers=dict(Counter(c["first_blocker"] for c in rows if c.get("first_blocker"))),
                **{k:state[v] for k,v in (("armed","armed"),("orders","order"),("qualified","qualified"),("fills","filled"))})


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("blind",type=Path)
    parser.add_argument("run",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    blind=read(args.blind)
    candidates=read(args.run/"candidates.jsonl")
    sessions=read(args.run/"sessions.jsonl")
    metrics=json.loads((args.run/"metrics.json").read_text())
    predicted={key(s["pair"],s["date"],c["side"],c["arm"]):c for s in blind for c in s["baseline"]}
    actual={key(c["symbol"],c["day"],c["branch"],c["arm"]):c for c in candidates if c["variant"]=="baseline"}
    lookup={(s["pair"],s["date"]):s for s in blind}
    rows=[]
    for k in sorted(predicted.keys()|actual.keys()):
        b,c=predicted.get(k),actual.get(k)
        diff=compare(b,c) if b and c else [["arm_presence",bool(b),bool(c)]]
        rows.append(dict(pair=k[0],day=k[1],branch=k[2],arm=k[3],id=c["id"] if c else None,
                         expected=b and b["status"],actual=c and c["events"][-1]["state"],
                         differences=diff,verdict="fail" if diff else "pass"))
    metric_diffs=[]
    for g in metrics:
        match=lambda row: all(row[k]==g[k] for k in ("variant","symbol","split"))
        ss=[s for s in sessions if match(s)]
        cs=[c for c in candidates if match(c) and c["branch"]==g["branch"]]
        independent=metric(cs,ss,g)
        for k,v in independent.items():
            if v!=g[k]:
                metric_diffs.append([g["symbol"],g["variant"],g["split"],g["branch"],k,v,g[k]])
    strict=[c for c in candidates if c["variant"]=="strict"]
    strict_fail=[c["id"] for c in strict if c["events"][-1].get("reason")!="UNKNOWN_CALENDAR" or
                 any(e["state"] in ("qualified","order","filled","closed") for e in c["events"])]
    session_diff=[]
    for s in sessions:
        b=lookup[s["symbol"],s["day"]]
        if (s["midnight"],s["bars_3m"],s["split"])!=(b["midnight_bid"],b["complete_prefix"],b["split"]):
            session_diff.append(s["session"])
    seek={}
    for c in sorted(actual.values(),key=lambda c:(c["arm"],c["id"])):
        if c["split"]!="holdout":
            continue
        st=c["events"][-1]["state"]
        if st in ("closed","unfilled","rejected"):
            seek.setdefault((c["symbol"],c["branch"],st),c["id"])
    no_signal=[]
    for pair in ("AUDUSD","GBPUSD"):
        for s in sessions:
            if (s["variant"],s["symbol"],s["split"],s["complete"],s["candidates"])==("baseline",pair,"holdout",True,0):
                b=lookup[pair,s["day"]]
                no_signal.append(dict(pair=pair,day=s["day"],blind_arms=len(b["baseline"]),id=s["session"],replay=s["replay"]))
                break
    sample=[r for r in rows if r["id"] in set(seek.values()) or r["day"]=="2026-06-12"]
    for r in sample:
        c=actual.get(key(r["pair"],r["day"],r["branch"],r["arm"]))
        b=predicted.get(key(r["pair"],r["day"],r["branch"],r["arm"]))
        if c:
            r.update(replay=c["replay"],actual_events=[e["state"] for e in c["events"]],
                     actual_resolution=c["events"][-1].get("reason"))
        if b:
            r.update(blind_volume=b.get("volume"),blind_median=b.get("volume_median"),blind_gap=b.get("entry_gap"),
                     blind_entry=b.get("entry"),blind_stop=b.get("stop"),blind_target=b.get("target"),
                     blind_outcome=b.get("outcome"),blind_fill=b.get("fill"),blind_exit=b.get("exit"))
        for tz,label in (("America/New_York","ny"),("Asia/Kolkata","ist")):
            r[label]=datetime.fromtimestamp((c or {}).get("decision",r["arm"]),ZoneInfo(tz)).isoformat()
    fail=[r for r in rows if r["differences"]]
    field_counts=Counter(d[0] for r in fail for d in r["differences"])
    summary=dict(blind_arms=len(predicted),actual_arms=len(actual),union=len(rows),rows_without_differences=len(rows)-len(fail),
                 differences=field_counts,
                 blind_only_orders=[k for k in predicted if predicted[k]["status"]=="order" and not event(actual.get(k,{"events":[]}),"order")],
                 actual_only_orders=[k for k in actual if event(actual[k],"order") and predicted.get(k,{}).get("status")!="order"],
                 strict_candidates=len(strict),strict_policy_mismatches=strict_fail,
                 metric_groups=len(metrics),metric_discrepancies=metric_diffs,session_discrepancies=session_diff,
                 complete_no_signal=no_signal,sample_size=len(sample))
    args.output.mkdir(exist_ok=False)
    for name,data in (("comparison-summary",summary),("selected-cases",sample)):
        (args.output/(name+".json")).write_text(json.dumps(data,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
    (args.output/"case-comparison.jsonl").write_text("".join(json.dumps(r,separators=(",",":"),sort_keys=True)+"\n" for r in rows),encoding="utf-8",newline="\n")
    print(json.dumps(summary,indent=2))


if __name__=="__main__":
    main()
