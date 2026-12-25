"""Evaluate both frozen workflows in read-only storage and reconcile every case."""
import argparse
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
import json
from math import ceil
from pathlib import Path

from research_backend.app.midnight_detector import detect
from research_backend.app.midnight_execution import simulate
from research_backend.app.midnight_grade import grade
from research_backend.app.midnight_market import Market, session_for, stamp
from research_backend.app.midnight_policy import calendar_gate
from research_backend.app.midnight_versions import context_rules, external_rules, rules_digest, sequential_rules

ROOT=Path(__file__).resolve().parents[2]
RULES=ROOT/"research_backend/app/midnight_rules.json"


def canonical(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)


def digest(x):
    return sha256(canonical(x).encode()).hexdigest()


def population(rules):
    d=date.fromisoformat(rules["start"])
    days=[]
    while d<date.fromisoformat(rules["end_exclusive"]):
        if d.weekday()<5:
            days.append(d)
        d+=timedelta(days=1)
    boundary=days[-ceil(len(days)*rules["holdout_fraction"])]
    return [(d,"reference" if str(d)==rules["reference"] else "holdout" if d>=boundary else "development") for d in days]


def evaluate(market,symbol,day,split,rules,variant,cutoff,calendar=None):
    q,minutes,previous=session_for(market,day,variant)
    cfg=rules["variants"][variant]
    close=stamp(day,rules["end_hour"])
    cases,coverage=detect(symbol,day,minutes,q,previous,cfg,rules,variant,cutoff,calendar)
    simulate(cases,q,minutes,close,cutoff,rules,cfg,calendar)
    key=f"{symbol}/{day}/{variant}"
    common=dict(session=key,split=split,feed=rules["feed"],rule_version=rules["rule_version"],config_hash=digest({**rules,"variants":cfg}),
                partition=market.parts.get(str(day),{}).get("sha256"))
    for c in cases:
        c.update(common)
        c['steps']=grade(c)
        c['weakest_evidence']=next((f'{k}: {v}' for k,v in c['steps'].items() if v in ('FAIL','UNKNOWN','UNKNOWN_CALENDAR','MISSING_OR_CONFLICTING_BIAS','NO_15M_REACTION','NO_SWEEP','AWAITING_OR_NO_CLOSE_BREAK')), 'Historical event times; no recorded arrival or queue position')
        c["replay"]=f"/?midnight={key}&case={c['id']}&at={c.get('decision',c['arm'])}"
        c["process_grade"]="PASS" if any(e["state"]=="qualified" for e in c["events"]) else "NO_TRADE"
        c["first_blocker"]=next((e.get("reason") for e in c["events"] if e["state"] in
                                ("rejected","ambiguous","invalidated","expired","unresolved","unfilled")),None)
    lo,hi=q[:,0].searchsorted([stamp(day)*1000,min(close,cutoff)*1000+1])
    summary=dict(**common,day=str(day),symbol=symbol,variant=variant,midnight=coverage["midnight"],
                 first_missing=coverage["first_missing"],complete=coverage["bars_3m"]==100,
                 bars_3m=coverage["bars_3m"],bars_15m=coverage["bars_15m"],quotes=int(hi-lo),
                 tick_volume_available=bool(hi>lo),candidates=len(cases),
                 calendar=calendar_gate(calendar,[symbol[:3],symbol[3:]],stamp(day,2),30) if variant!="baseline" else "NOT_REQUIRED",
                 replay=f"/?midnight={key}&at={close}")
    if getattr(market, "rollover", False):
        summary["previous_fx_day"] = previous.record() if previous else None
    if variant in ("normalized", "reference", "adaptive"):
        summary["m1"] = coverage["m1"]
    if variant == "adaptive":
        summary.update(discovery=coverage["discovery"], merged=coverage["merged"])
    if variant in ("context", "normalized"):
        summary["m15_contexts"] = coverage["m15_contexts"]
    return summary,cases


def metrics(sessions,cases):
    output=[]
    for variant in dict.fromkeys(s["variant"] for s in sessions):
        for symbol in ("AUDUSD","GBPUSD"):
            for split in ("development","holdout","reference"):
                population=[s for s in sessions if (s["variant"],s["symbol"],s["split"])==(variant,symbol,split)]
                for branch in ("short","long"):
                    group=[c for c in cases if (c["variant"],c["symbol"],c["split"],c["branch"])==(variant,symbol,split,branch)]
                    states=Counter(e["state"] for c in group for e in c["events"])
                    outcomes=sorted((e["ms"],c["id"],e["net_R"]) for c in group for e in c["events"] if e["state"]=="closed")
                    returns=[v for _,_,v in outcomes]
                    wins=sum(v for v in returns if v>0)
                    losses=-sum(v for v in returns if v<0)
                    balance=peak=dd=0
                    for r in returns:
                        balance+=r
                        peak=max(peak,balance)
                        dd=max(dd,peak-balance)
                    final=Counter(c["events"][-1]["state"] for c in group)
                    reasons=Counter(c["first_blocker"] for c in group if c["first_blocker"])
                    output.append(dict(variant=variant,symbol=symbol,split=split,branch=branch,sessions=len(population),
                              missing=sum(not s["complete"] for s in population),no_candidate_sessions=len(population)-len({c["day"] for c in group}),
                              candidates=len(group),armed=states["armed"],qualified=states["qualified"],orders=states["order"],
                              fills=states["filled"],closed=len(returns),wins=sum(v>0 for v in returns),
                              losses=sum(v<0 for v in returns),breakeven=sum(v==0 for v in returns),
                              aggregate_net_R=sum(returns) if returns else None,mean_net_R=sum(returns)/len(returns) if returns else None,
                              profit_factor=wins/losses if losses else None,max_drawdown_R=dd if returns else None,
                              excluded_from_return=len(group)-len(returns),final_states=dict(final),blockers=dict(reasons)))
    return output


def write_jsonl(path,rows):
    path.write_bytes("".join(canonical(row)+"\n" for row in rows).encode())


def run(data,manifest_file,out,*,v2=False,calendar_path=None,code_sha=None,rollover=False,sequential=False,external=False,context=False):
    from research_backend.app.midnight_calendar import inputs, load_calendar
    from scripts.midnight_calendar_report import by_split, enrich, revision, summaries, trades
    if sum((sequential,external,context)) > 1:
        raise ValueError("Select one version per run")
    workflow = "context" if context else "external" if external else "sequential" if sequential else "strict"
    rollover = rollover or sequential or external or context
    v2=v2 or calendar_path is not None or rollover
    calendar=load_calendar(calendar_path) if v2 else None
    revision_sha=revision(ROOT,code_sha) if v2 else None
    rules=json.loads(RULES.read_text())
    if context:
        rules = context_rules(rules)
    elif external:
        rules = external_rules(rules)
    elif sequential:
        rules = sequential_rules(rules)
    rules_hash = rules_digest(RULES, workflow)
    manifest=json.loads(manifest_file.read_text())
    if manifest["feed"]!=rules["feed"]:
        raise ValueError("Feed mismatch")
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("Use a clean output directory")
    sessions=[]
    cases=[]
    for symbol in rules["pairs"]:
        market=Market(data,manifest,symbol,rollover=rollover)
        for day,split in population(rules):
            for variant in rules["variants"]:
                summary,found=evaluate(market,symbol,day,split,rules,variant,stamp(day,5)+60,calendar)
                sessions.append(summary)
                cases.extend(found)
    if len({c["id"] for c in cases})!=len(cases) or sum(s["candidates"] for s in sessions)!=len(cases):
        raise ValueError("Session/candidate reconciliation failed")
    if v2:
        pin=inputs(sha256(manifest_file.read_bytes()).hexdigest(),rules_hash,calendar,rollover=rollover)
        enrich(sessions,cases,rules,calendar,pin)
        for kind,rows in trades(cases).items():
            write_jsonl(out/(kind+'.jsonl'),rows)
        (out/'workflow-splits.json').write_bytes((json.dumps(by_split(sessions,cases),sort_keys=True,indent=2)+'\n').encode())
        (out/'calendar-coverage.json').write_bytes((json.dumps(summaries(sessions,cases,workflow),sort_keys=True,indent=2)+'\n').encode())
    write_jsonl(out/"sessions.jsonl",sessions)
    write_jsonl(out/"candidates.jsonl",cases)
    (out/"metrics.json").write_bytes((json.dumps(metrics(sessions,cases),sort_keys=True,indent=2)+"\n").encode())
    hashes={p.name:sha256(p.read_bytes()).hexdigest() for p in sorted(out.iterdir())}
    receipt=dict(manifest_sha256=sha256(manifest_file.read_bytes()).hexdigest(),rules_sha256=rules_hash,
                 outputs=hashes,sessions=len(sessions),candidates=len(cases))
    if v2:
        receipt.update(run=pin,code_sha=revision_sha,timezone=rules['session_tz'],
                       calendar_taxonomy=calendar.taxonomy if calendar else None)
    if rollover:
        files = [RULES.with_name(f"midnight_{name}.py") for name in
                 ("calendar", "market", "detector", "execution", "policy", "grade")]
        if sequential or external or context:
            files.append(RULES.with_name("midnight_versions.py"))
        if external or context:
            files.append(RULES.with_name("midnight_external.py"))
        files.extend((Path(__file__), ROOT/"scripts/midnight/midnight_calendar_report.py"))
        receipt["evaluator_sha256"] = {p.name: sha256(p.read_bytes()).hexdigest() for p in files}
    (out/"receipt.json").write_bytes((canonical(receipt)+"\n").encode())
    print(canonical(receipt))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data",required=True,type=Path)
    cli.add_argument("--manifest",type=Path,required=True)
    cli.add_argument("--out",type=Path,required=True)
    cli.add_argument('--v2',action='store_true',help='Write pinned v2 control, event ledgers and calendar coverage')
    cli.add_argument('--calendar',type=Path,help='Cutoff-published normalized calendar manifest (implies --v2)')
    cli.add_argument('--code-sha',help='Frozen checkout revision recorded in v2 receipt; defaults to HEAD')
    cli.add_argument("--rollover",action="store_true",help="Use v3 observed prior-day levels across NY rollover gaps")
    versions = cli.add_mutually_exclusive_group()
    versions.add_argument("--context", action="store_true", help="Run Midnight Context First v4")
    versions.add_argument("--external", action="store_true", help="Run Midnight External v3 with D1/H4 targets")
    versions.add_argument("--sequential",action="store_true",help="Run only Midnight Sequential v2 with rollover handling")
    args=cli.parse_args()
    run(args.data,args.manifest,args.out,v2=args.v2,calendar_path=args.calendar,code_sha=args.code_sha,rollover=args.rollover,sequential=args.sequential,external=args.external,context=args.context)
