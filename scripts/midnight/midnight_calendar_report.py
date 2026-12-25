"""V2 calendar receipts and disaggregated, deterministic historical audit exports."""
from collections import Counter
from datetime import date
import re
import subprocess

from research_backend.app.midnight_calendar import annotate_gates, calendar_segments, evidence
from research_backend.app.midnight_market import stamp


def revision(root, requested):
    if requested and not re.fullmatch(r"[0-9a-f]{40}",requested):
        raise ValueError("--code-sha requires a full Git commit")
    rev = subprocess.check_output(["git","rev-parse","--verify",(requested or "HEAD")+"^{commit}"],
                                  cwd=root,text=True).strip()
    if requested:
        relevant = ["scripts/midnight/midnight_backtest.py", "scripts/midnight/midnight_calendar_report.py",
                    "research_backend/app/midnight_*", "research_backend/app/fvg.py",
                    "research_backend/app/pivots.py"]
        subprocess.run(["git","diff","--quiet",rev,"--",*relevant],cwd=root,check=True)
    return rev


def enrich(sessions,cases,rules,calendar,pins):
    """Session rows cover the entire scheduled population, including market gaps."""
    structural = next(v for v in rules["variants"] if v != "baseline")
    window = rules["variants"][structural]["news_exclusion_minutes"]
    suffix="&run="+pins["id"]
    for r in sessions:
        r["replay"]+=suffix
        r["run_id"]=pins["id"]
        r["id"]=f'{pins["id"]}/{r["session"]}'
        day=date.fromisoformat(r["day"])
        r["start"]=stamp(day,rules["open_hour"])
        r["end"]=stamp(day,rules["end_hour"])
        r["cutoff"]=r["end"]+60
        if r["variant"]=="baseline":
            continue
        ccys=(r["symbol"][:3],r["symbol"][3:])
        segments=calendar_segments(calendar,ccys,r["start"],r["end"],window)
        r["calendar_windows"]=segments
        counts=Counter()
        for segment in segments:
            counts[segment["status"]]+=segment["end"]-segment["start"]
        r["calendar_seconds"]={s:counts[s] for s in ("PASS","NEWS_BLACKOUT","UNKNOWN_CALENDAR")}
    for c in cases:
        c["replay"]+=suffix
        c["run_id"]=pins["id"]
        c["source_session_id"]=f'{pins["id"]}/{c["session"]}'
        if c["variant"]!="baseline":
            ccys=(c["symbol"][:3],c["symbol"][3:])
            c["calendar_scan"]=evidence(calendar,ccys,c["arm"]-180,window)
            if c.get("decision") is not None:
                c["calendar_decision"]=evidence(calendar,ccys,c["decision"],window)
            annotate_gates(c,calendar,window)


def trades(cases):
    ledgers={"orders":[],"fills":[],"exits":[]}
    names={"order":"orders","filled":"fills","closed":"exits"}
    for c in cases:
        order_id=f"{c['run_id']}/{c['id']}/order"
        for event in c["events"]:
            kind=event["state"]
            if kind not in names:
                continue
            ledgers[names[kind]].append(dict(id=f"{c['run_id']}/{c['id']}/{kind}",order_id=order_id,
                       case_id=c["id"],run_id=c["run_id"],variant=c["variant"],session=c["session"],
                       symbol=c["symbol"],day=c["day"],split=c["split"],branch=c["branch"],decision=c["decision"],
                       partition=c["partition"],plan=c["plan"],event=event,replay=c["replay"]))
    return ledgers


def summaries(sessions,cases,variant="strict"):
    out=[]
    for symbol in sorted({r["symbol"] for r in sessions}):
        for split in ("development","holdout","reference"):
            group=[r for r in sessions if (r["symbol"],r["split"],r["variant"])==(symbol,split,variant)]
            found=[c for c in cases if (c["symbol"],c["split"],c["variant"])==(symbol,split,variant)]
            seconds=Counter()
            for r in group:
                seconds.update(r["calendar_seconds"])
            gates={}
            blockers=Counter()
            for c in found:
                if c["first_blocker"]:
                    blockers[c["first_blocker"]]+=1
                for gate,value in c["steps"].items():
                    gates.setdefault(gate,Counter())[value]+=1
                for gate,value in c["gates"].items():
                    gates.setdefault("admission_"+gate,Counter())[value]+=1
            spans=[r["calendar_seconds"] for r in group]
            out.append(dict(symbol=symbol,split=split,sessions=len(group),market_complete=sum(r["complete"] for r in group),
                scheduled_seconds=sum(seconds.values()),calendar_seconds=dict(seconds),
                fully_unknown_sessions=sum(bool(s["UNKNOWN_CALENDAR"]) and not s["PASS"] and not s["NEWS_BLACKOUT"] for s in spans),
                partial_calendar_sessions=sum(bool(s["UNKNOWN_CALENDAR"]) and bool(s["PASS"]+s["NEWS_BLACKOUT"]) for s in spans),
                any_clear_sessions=sum(bool(s["PASS"]) for s in spans),any_blackout_sessions=sum(bool(s["NEWS_BLACKOUT"]) for s in spans),
                candidates=len(found),gates=gates,first_blockers=blockers))
    return out


def by_split(sessions, cases):
    """Portfolio drawdown follows exits from both pairs and directions, in UTC order."""
    rows = []
    for variant in dict.fromkeys(s["variant"] for s in sessions):
        for split in ("development", "holdout", "reference"):
            selected = [c for c in cases if (c["variant"], c["split"]) == (variant, split)]
            session_count = sum((s["variant"], s["split"]) == (variant, split) for s in sessions)
            by_state = Counter(e["state"] for c in selected for e in c["events"])
            closes = sorted((e["ms"], c["id"], e["net_R"]) for c in selected for e in c["events"] if e["state"] == "closed")
            returns = [r for _, _, r in closes]
            gains, losses = sum(r for r in returns if r > 0), -sum(r for r in returns if r < 0)
            balance = peak = drawdown = 0
            for value in returns:
                balance += value
                peak = max(peak, balance)
                drawdown = max(drawdown, peak - balance)
            gates = {}
            for case in selected:
                for name, outcome in case["steps"].items():
                    gates.setdefault(name, Counter())[outcome] += 1
                for name, outcome in case.get("gates", {}).items():
                    gates.setdefault("admission_"+name, Counter())[outcome] += 1
            status = Counter(c.get("calendar_scan", {}).get("status") for c in selected) if variant != "baseline" else {}
            rows.append(dict(variant=variant,split=split,scheduled_pair_sessions=session_count,
                             candidates=len(selected),gates=gates,admission_calendar=status,states=by_state,
                             first_blockers=Counter(c["first_blocker"] for c in selected if c["first_blocker"]),
                             orders=by_state["order"],fills=by_state["filled"],closed=len(closes),
                             excluded_from_returns=len(selected)-len(closes),
                             net_R=sum(returns) if returns else None, mean_R=sum(returns)/len(returns) if returns else None,
                             profit_factor=gains/losses if losses else None, gross_gain_R=gains,gross_loss_R=losses,
                             max_drawdown_R=drawdown if returns else None))
    return rows
