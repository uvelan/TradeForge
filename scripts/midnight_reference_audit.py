"""Audit V6 independently from the ledgers. Screenshot labels never enter detection."""
import argparse
from collections import Counter
import csv
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path

from research_backend.app.midnight_history import HISTORY, V6_VARIANTS
from research_backend.app.midnight_market import Market, NY, stamp
from research_backend.app.midnight_normalized import read_evidence
from research_backend.app.midnight_calendar import load_calendar
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_backtest import evaluate

BROKERS = {"brokers-mt5": "MetaQuotes", "exness": "Exness", "dukascopy": "Dukascopy"}
DAY = date(2026, 6, 12)
# For validation only. Match the actual M3 impulse's start and both price intervals.
EXPECTED = [
    ("GBPUSD", "short", 150, (134074,134094), (134056,134078), 134059),
    ("AUDUSD", "short", 135, (70379,70400), (70358,70374), 70360),
    ("AUDUSD", "long", 222, (70379,70400), (70227,70244), 70252),
]


def save(path, rows):
    with path.open("w", encoding="utf8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def audit_examples(root, cases):
    raw = (root/"manifest.json").read_bytes()
    manifest = json.loads(raw)
    m1 = read_evidence((root/"verified-m1.json").read_bytes(),manifest["feed"],sha256(raw).hexdigest())
    calendar = load_calendar(root/"calendar.json")
    for pair, side, middle, zone, entry_gap, entry in EXPECTED:
        found = [c for c in cases if c["symbol"] == pair and c["branch"] == side
                 and c["entry_gap"]["sources"][1] == stamp(DAY)+middle*60]
        if len(found) != 1:
            raise ValueError(f"{root.name} {pair} {side} expected one match, got {len(found)}")
        case, = found
        market = Market(root,manifest,pair,rollover=True,verified_minutes=m1)
        ticks = market.load(DAY)[0]
        def bid(t, length):
            left, right = ticks[:,0].searchsorted([t*1000,(t+length)*1000])
            return ticks[left:right,1]
        for key, length, expected in [("zone",900,zone),("entry_gap",180,entry_gap)]:
            z = case[key]
            a,b,c = z["sources"]
            assert a+length == b == c-length and c+length == z["known"]
            first, third = bid(a,length), bid(c,length)
            actual = (max(third), min(first)) if z["side"]=="short" else (max(first), min(third))
            assert actual == (z["lo"], z["hi"])
            assert max(actual[0],expected[0]) < min(actual[1],expected[1])
        mss = case["mss"]
        close = bid(mss["at"]-180,180)[-1]
        assert (close < mss["broken"] if side=="short" else close > mss["broken"])
        assert case["zone"]["known"] <= case["arm"]-180 < mss["at"] <= case["decision"]
        # Re-evaluate one second before and exactly at confirmation, without the future ticks.
        load = market.load
        for delta in (-1,0):
            cutoff = case["decision"]+delta
            def truncated(d):
                q, minutes = load(d)
                if d != DAY:
                    return q, minutes
                return q[q[:,0]<=cutoff*1000], {t:b for t,b in minutes.items() if t+60<=cutoff}
            market.load = truncated
            _, replay = evaluate(market,pair,DAY,"audit",rules_for("reference"),"reference",cutoff,calendar)
            match = [c for c in replay if c["id"] == case["id"]]
            if delta:
                assert not match
            else:
                at, = match
                assert all(at[k] == case[k] for k in ("plan","entry_gap","zone","mss","gates","volume"))
        states = [e["state"] for e in case["events"]]
        yield dict(broker=BROKERS[root.name], symbol=pair, side=side, pattern=case["pattern"],
                   confirmed_NY=datetime.fromtimestamp(case["decision"], NY).strftime("%H:%M"),
                   marked_entry=entry/1e5, detected_edge=case["plan"]["entry"]/1e5,
                   delta_pips=(case["plan"]["entry"]-entry)/10, qualified="qualified" in states,
                   filled="filled" in states, blocker=case["first_blocker"], replay=case["replay"])

def run(out, rerun=None):
    out.mkdir(exist_ok=True, parents=True)
    examples, orders, summaries = [], [], []
    sessions, known, prior = {}, {}, {}
    for folder, broker in BROKERS.items():
        root = HISTORY/folder
        study = rerun/folder if rerun else root/"comparison-v6"
        receipt = json.loads((study/"receipt.json").read_bytes())
        previous = json.loads((root/"comparison-v5"/"receipt.json").read_bytes())
        assert all(receipt["pins"][key]==pin for key,pin in previous["pins"].items())
        sessions[broker] = []
        refs = []
        for name in ("sessions.jsonl","candidates.jsonl"):
            full, old = sha256(),sha256()
            with (study/name).open("rb") as file:
                for line in file:
                    full.update(line)
                    if b'"variant":"reference"' not in line:
                        old.update(line)
                    if name == "sessions.jsonl":
                        row = json.loads(line)
                        if row["variant"] in V6_VARIANTS:
                            sessions[broker].append(row)
                    elif b'"variant":"reference"' in line or b'"state":"order"' in line:
                        c = json.loads(line)
                        if c["variant"] not in V6_VARIANTS:
                            continue
                        events = {e["state"]:e for e in c["events"]}
                        if c["variant"] == "reference":
                            if c["day"] == str(DAY):
                                refs.append(c)
                            if "qualified" in events:
                                plan = c["plan"]
                                assert all(g=="PASS" for g in c["gates"].values())
                                assert plan["size"]["risk_usd"] <= 50 and plan["risk"] <= 200
                                assert 1.5 <= plan["planned_R"] <= 2 and plan["spread_risk"] <= 0.25
                                assert c["volume"]["passed"] and c["impulse"]["passed"]
                            else:
                                assert "order" not in events
                        if "order" in events:
                            final = c["events"][-1]
                            orders.append(dict(broker=broker,version=c["variant"],symbol=c["symbol"],
                                day=c["day"],side=c["branch"],filled="filled" in events,
                                state=final["state"],reason=final.get("reason"),net_R=final.get("net_R"),replay=c["replay"]))
            assert full.hexdigest()==receipt["outputs"][name],name
            assert old.hexdigest()==previous["outputs"][name],(broker,name)
        examples.extend(audit_examples(root,refs))
        known[broker] = {(r["symbol"],r["day"]) for r in sessions[broker]
                         if r["variant"]=="strict" and r["complete"] and r["unknown_seconds"]==0}
        prior[broker] = {(r["symbol"],r["day"]) for r in sessions[broker]
                         if r["variant"]=="reference" and r["m1"]["complete"]}
        print(broker,"V1-V5 unchanged, raw gaps and causal cutoffs verified")

    common = set.intersection(*known.values())
    complete = common.intersection(*prior.values())
    print("Matched sessions",len(common),"verified prior day",len(complete))
    for sample, selected in [("full",None),("common",common),("common_prior",complete),
                             ("common_ex_reference",{p for p in common if p[1]!=str(DAY)})]:
        for broker, records in sessions.items():
            for pair in ("AUDUSD","GBPUSD","Both"):
                for i,version in enumerate(V6_VARIANTS,1):
                    rows = [r for r in records if r["variant"]==version and pair in ("Both",r["symbol"])
                            and (selected is None or (r["symbol"],r["day"]) in selected)]
                    stats = Counter()
                    for r in rows:
                        stats.update(r["states"])
                    summaries.append(dict(sample=sample,broker=broker,symbol=pair,model="V"+str(i),
                        workflow=version,sessions=len(rows),complete=sum(r["complete"] for r in rows),
                        candidates=sum(r["candidates"] for r in rows),decisions=sum(r["decisions"] for r in rows),
                        qualified=stats["qualified"],orders=stats["order"],fills=stats["filled"],closed=stats["closed"],
                        net_R=round(sum(r["net_R"] for r in rows),6) if stats["closed"] else None))
                if pair=="Both":
                    print(sample,broker,[(r["orders"],r["fills"],r["net_R"]) for r in summaries[-6:]])
    save(out/"comparison.csv",summaries)
    save(out/"examples.csv",examples)
    save(out/"orders.csv",orders)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out",type=Path)
    parser.add_argument("--rerun", type=Path, help="Comparison outputs grouped by archive folder")
    args = parser.parse_args()
    run(args.out, args.rerun)
