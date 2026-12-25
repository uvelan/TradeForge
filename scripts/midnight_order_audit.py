"""Reconcile Midnight orders against broker ticks. Read-only, post-session diagnostics."""
import argparse
from collections import Counter
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from research_backend.app.midnight_history import HISTORY
from research_backend.app.midnight_market import Market, NY, stamp
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_learning import FEEDS, require
from scripts.midnight_walk_report import save


def first_index(mask):
    hits=np.flatnonzero(mask)
    return int(hits[0]) if len(hits) else None


def clock(ms):
    return datetime.fromtimestamp(ms/1000,NY).strftime("%H:%M:%S.%f")[:-3] if ms is not None else ""


def audit(case, ticks, day, rules):
    """Check the first possible entry, all cancellation clocks and the first exit."""
    cfg=rules["variants"]["adaptive"]
    order,=[a for a in case["execution"] if a["state"]=="order"]
    final=case["execution"][-1]
    t=case["decision"]*1000
    start=t+rules["latency_ms"]
    require(order["ms"]==start, "Order activation mismatch")
    end=stamp(day,5)*1000
    ms=ticks[:,0]
    a,b=map(int,ms.searchsorted([start,end]))
    require(0<a<b and b<len(ticks),"Missing session bracket")
    side=case["side"]
    buy=side=="long"
    sign=1 if buy else -1
    book=2 if buy else 1
    exit_book=3-book
    plan=case["plan"]
    limit=plan["entry"]
    risk=plan["risk"]
    px=ticks[a:b]
    distance=sign*(px[:,book]-limit)
    spread=px[:,2]-px[:,1]
    progress=sign*(px[:,exit_book]-limit)
    touches=first_index(distance<=0)
    bid_touch=first_index(sign*(px[:,1]-limit)<=0)
    gaps=np.diff(ms[a-1:b])
    deadlines=[]
    # Quote sequence, then gate priority within a tick. The stale timer fires
    # without a new tick and wins even if the next quote crosses the limit.
    for rank,(mask,reason) in enumerate((
        (gaps>cfg["quote_max_age_ms"],"STALE_QUOTE"),
        ((spread>cfg["spread_max_points"])|(spread/risk>cfg["spread_max_risk_fraction"]),"SPREAD_GATE"),
        (progress>=cfg["maximum_progress"]*abs(plan["target"]-limit),"EXHAUSTED_TARGET"),
        (progress<=-risk,"STOP_BEFORE_FILL"),
        (distance<=0,"filled"))):
        hit=first_index(mask)
        if hit is not None:
            deadlines.append((hit,rank,reason))
    require(bool(deadlines),"Session has no supported terminal trigger")
    index,_,trigger=min(deadlines)
    i=a+index
    stale=trigger=="STALE_QUOTE"
    event_ms=int(ms[i-1])+cfg["quote_max_age_ms"]+1 if stale else int(ms[i])
    filled=trigger=="filled"
    actual=next((e for e in case["execution"] if e["state"]=="filled"),None)
    require(bool(actual)==filled and (actual or final)["ms"]==event_ms, "Entry or cancellation mismatch")
    if not filled:
        require(final["reason"]==trigger and final["state"]=="unfilled","Cancellation reason mismatch")
    if stale:
        require(final["last_quote_ms"]==ms[i-1] and final["max_age_ms"]==cfg["quote_max_age_ms"],
                "Stale timestamp mismatch")
    def at(index):
        return int(ms[a+index]) if index is not None else None
    touch=at(touches)
    active=index if stale else index+1
    result=dict(side=side,decision_ny=clock(t),entry_side="ask" if buy else "bid",
                entry_points=limit,risk_points=risk,trigger=trigger,trigger_ny=clock(event_ms),
                seconds_pending=(event_ms-start)/1000,active_quotes=active,
                closest_points=int(distance[:active].min()) if active else None,
                first_bid_touch_ny=clock(at(bid_touch)),first_executable_side_touch_ny=clock(touch),
                touch_status="filled" if filled else "never" if touch is None else
                    "after_cancel" if touch>event_ms else "gate_on_touch",
                touch_delay_s=(touch-event_ms)/1000 if touch is not None else None,
                previous_quote_ny=clock(int(ms[i-1])) if stale else "",
                next_quote_ny=clock(int(ms[i])) if stale else "",gap_ms=int(gaps[index]) if stale else None,
                progress_at_cancel_pct=round(100*progress[index]/abs(plan["target"]-limit),2)
                    if trigger=="EXHAUSTED_TARGET" else None,
                outcome=final["reason"],net_r=case["net_r"],exit_ny="",seconds_in_trade=None,
                favorable_r=None,adverse_r=None,exit_trigger="",far_edge_points=None,exit_bar_close=None)
    if not filled:
        return result
    require(actual["quote"]["row"]==i and actual["price"]==limit and actual["side"]==result["entry_side"],
            "Fill side, price or ordinal mismatch")
    # Recover the outer edge directly from the first bid candle of the M3 gap.
    left,right=ms.searchsorted([t-540000,t-360000])
    far=int((max if buy else min)(ticks[left:right,1]))
    extreme=plan["stop"]+sign*cfg["stop_buffer_points"]
    result["far_edge_points"]=far
    last_boundary=t
    for j in range(i+1,b+1):
        instant=int(ms[j])
        require(instant-int(ms[j-1])<=rules["quote_gap_ms"],"Unresolved quote gap")
        exit_price=int(ticks[j,exit_book])
        bar=instant//180000*180000
        why=None
        if sign*(exit_price-plan["stop"])<=0:
            why="STOP"
        elif sign*(exit_price-plan["target"])>=0:
            why="TARGET"
            exit_price=plan["target"]
        elif bar>last_boundary:
            prior=int(ticks[j-1,1])
            if sign*(prior-far)<0 or sign*(prior-extreme)<0:
                why="THESIS_EXIT"
                result["exit_bar_close"]=prior
                result["exit_trigger"]="sweep" if sign*(prior-extreme)<0 else "gap"
            last_boundary=bar
        if why is None and instant>=end:
            why="TIME_EXIT"
        if why:
            require(final["state"]=="closed" and final["reason"]==why and final["ms"]==instant
                    and final["quote"]["row"]==j and final["price"]==exit_price
                    and final["side"]==("bid" if buy else "ask")
                    and case["net_r"]==sign*(exit_price-limit)/risk,"Exit or realized R mismatch")
            path=sign*(ticks[i:j+1,exit_book]-limit)/risk
            result.update(exit_ny=clock(instant),seconds_in_trade=(instant-event_ms)/1000,
                          favorable_r=round(max(0,float(path.max())),4),adverse_r=round(min(0,float(path.min())),4))
            return result
    raise ValueError("No matching exit")


def verify_sources(root, records):
    """Reconcile separately captured windows with the same native broker in every case."""
    checks={}
    for broker in FEEDS:
        folder=root/"sources"/broker
        path=folder/"checks.json"
        if not path.exists():
            continue
        for source in json.loads(path.read_bytes()):
            key=(broker,source["case"])
            require(key not in checks and source["match"],"Conflicting source check")
            checks[key]=source
    verified=[]
    for row in records:
        if row["origin"]!="additional":
            continue
        broker=row["broker"]
        src=checks.pop((broker,row["case_id"]),None)
        if src is None:
            row["source_check"]="not captured"
            continue
        require(row["day"]==src["date"] and row["symbol"]==src["symbol"],"Wrong capture")
        day=date.fromisoformat(row["day"])
        start=int(datetime.fromisoformat(row["day"]+"T"+row["decision_ny"]).replace(tzinfo=NY).timestamp())-60
        end=stamp(day,5)+60
        samples=np.load(root/"sources"/broker/(row["case_id"]+".npy"),allow_pickle=False)
        require(len(samples)==src["ticks"] and sha256(samples.astype("<i8").tobytes()).hexdigest()==src["sha256"],
                "Source capture changed")
        history=HISTORY/broker
        market=Market(history,json.loads((history/"manifest.json").read_bytes()),row["symbol"])
        quotes=market.load(day)[0]
        a,b=quotes[:,0].searchsorted([start*1000,end*1000])
        require(np.array_equal(quotes[a:b],samples),"Broker stream differs from captured ticks")
        row["source_check"]=src["source"]
        verified.append(dict(broker=broker,**src))
    require(not checks,"Orphaned source checks")
    if verified:
        save(root/"source-checks.csv",verified)


def run(root):
    rules=rules_for("adaptive")
    records=[]
    for broker in FEEDS:
        folder=root/broker
        receipt=json.loads((folder/"receipt.json").read_bytes())
        raw=(folder/"historical.jsonl").read_bytes()
        require(sha256(raw).hexdigest()==receipt["sha256"],"Ledger mismatch")
        manifest=(HISTORY/broker/"manifest.json").read_bytes()
        doc=json.loads((root/"registration.json").read_bytes())
        require(receipt["pin"]==doc["feeds"][broker]["run"],"Unregistered run")
        from research_backend.app.midnight_history import local_runs
        pin,= [p for p,_ in local_runs() if p["id"]==receipt["pin"]]
        require(sha256(manifest).hexdigest()==pin["quote_manifest_sha256"],"Broker mismatch")
        markets={s:Market(HISTORY/broker,json.loads(manifest),s) for s in rules["pairs"]}
        for line in raw.splitlines():
            row=json.loads(line)
            symbol,day=row["symbol"],date.fromisoformat(row["day"])
            control={c["case"]:c for c in row["execution"] if c["state"]!="rejected"}
            proposals={c["case"]:c for c in row["forward"] if c["state"]!="rejected"}
            for key,c in (control|proposals).items():
                ticks=markets[symbol].load(day)[0]
                require(c["case"]==key,"Case ID mismatch")
                details=audit(c,ticks,day,rules)
                policy="execution" if key in control else "forward"
                link=f"/?midnight={symbol}/{day}/adaptive&policy={policy}&case={key}&at={c['decision']}&run={receipt['pin']}"
                records.append(dict(broker=broker,symbol=symbol,day=str(day),case_id=key,
                    origin="control" if key in control else "additional",confirmation=key in proposals,
                    pattern=c["pattern"],discovery=c.get("discovery"),**details,replay=link))
    for row in records:
        row["source_check"]=""
    verify_sources(root,records)
    save(root/"orders.csv",records)
    extra=[r for r in records if r["origin"]=="additional"]
    if extra:
        save(root/"additional.csv",extra)
    print(Counter((r["origin"],r["trigger"],r["touch_status"]) for r in records))
    print(Counter((r["origin"],r["outcome"],r["exit_trigger"]) for r in records if r["net_r"] is not None))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory",type=Path)
    run(cli.parse_args().directory)
