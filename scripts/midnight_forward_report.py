"""Separate paired historical and prospective results. Never pool the two ledgers."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from scripts.midnight_forward import code_hash
from scripts.midnight_learning import FEEDS, canonical, require
from scripts.midnight_prospective import next_day
from scripts.midnight_walk_report import metrics, save


def restore_origins(primary, alternate):
    """The spread ledger omits discovery when it replays a session. Match by case, not position."""
    original = {c["case"]: c for c in primary}
    require(len(original)==len(primary)==len(alternate) and
            original.keys()=={c["case"] for c in alternate}, "Discovery case drift")
    for case in alternate:
        src=original[case["case"]]
        require(case["decision"]==src["decision"] and case["plan"]==src["plan"]
                and case.get("discovery",src.get("discovery"))==src.get("discovery"),
                "Discovery provenance mismatch")
        case["discovery"]=src.get("discovery")
    return alternate


def order_counts(entries):
    """Count actual order and fill events separately from admission and closed results."""
    timelines=[{e["state"] for e in c["execution"]} for c in entries]
    placed=sum("order" in events for events in timelines)
    filled=sum("filled" in events for events in timelines)
    return dict(orders=placed,filled=filled,fill_pct=round(100*filled/placed,3) if placed else None,
                exhausted=sum(c["reason"]=="EXHAUSTED_TARGET" for c in entries),
                thesis_exits=sum(c["reason"]=="THESIS_EXIT" for c in entries),
                stops=sum(c["reason"]=="STOP" for c in entries))


def report(root):
    doc=json.loads((root/"registration.json").read_bytes())
    require(doc["code"]==code_hash(),"Changed policy")
    registration=sha256(canonical(doc).encode()).hexdigest()
    from scripts.midnight_cohort import identity
    extra=(root/"spread.json").is_file()
    if extra:
        arm=json.loads((root/"spread.json").read_bytes())
        require(arm["code"]==identity() and arm["primary"]==doc,"Spread study drift")
    summary,changes,status=[],[],[]
    for broker in FEEDS:
        folder=root/broker
        receipt=json.loads((folder/"receipt.json").read_bytes())
        raw=(folder/"historical.jsonl").read_bytes()
        require(receipt["pin"]==doc["feeds"][broker]["run"] and receipt["registration"]==registration
                and sha256(raw).hexdigest()==receipt["sha256"],"Unpinned historical ledger")
        historical=[json.loads(line) for line in raw.splitlines()]
        if extra:
            overlay=(folder/"spread.jsonl").read_bytes()
            require(sha256(overlay).hexdigest()==(folder/"spread.sha256").read_text(),"Spread ledger drift")
            for row,line in zip(historical,overlay.splitlines(),strict=True):
                other=json.loads(line)
                require((row["day"],row["symbol"])==(other["day"],other["symbol"]),"Session drift")
                row["spread"]=restore_origins(row["forward"],other["spread"])
        prospect=root/"prospective"/broker
        next_session,_=next_day(prospect,doc)
        future=[]
        for path in sorted(prospect.glob("*.json")):
            entry=json.loads(path.read_bytes())
            require(path.stem==entry["day"] and doc["first_session"]<=entry["day"]<str(next_session)
                    and entry["broker"]==broker and [s["symbol"] for s in entry["sessions"]]==doc["pairs"]
                    and all(s["day"]==entry["day"] for s in entry["sessions"]),"Unverified forward session")
            future.extend(entry["sessions"])
        status.append(dict(broker=broker,first=doc["first_session"],next=str(next_session),scored=len(future)//2))
        for scope,rows in (("historical",historical),("prospective",future)):
            if not rows:
                continue
            for pair in doc["pairs"]:
                sessions=[s for s in rows if s["symbol"]==pair]
                policies=["execution","forward"]
                if extra and scope=="historical":
                    policies.append("spread")
                for policy in policies:
                    entries=[c for s in sessions for c in s[policy]]
                    r=metrics(entries)
                    summary.append(dict(scope=scope,broker=broker,pair=pair,policy=policy,
                                        sessions=len(sessions),complete=sum(s["complete"] for s in sessions),
                                        **r,**order_counts(entries),win_pct=round(100*r["wins"]/r["closed"],3) if r["closed"] else None))
                for s in sessions:
                    old={c["case"]:c for c in s["execution"]}
                    for arm_name,c in ((name,c) for name in policies[1:] for c in s[name]):
                        b=old.get(c["case"])
                        if b and (b["state"],b["reason"],b["net_r"])==(c["state"],c["reason"],c["net_r"]):
                            continue
                        url=(f"/?midnight={pair}/{s['day']}/adaptive&policy={arm_name}"
                             f"&case={c['case']}&at={c['decision']}&run={receipt['pin']}") if scope=="historical" else ""
                        changes.append(dict(scope=scope,policy=arm_name,broker=broker,pair=pair,day=s["day"],case=c["case"],
                                            discovery=c.get("discovery"),control=b["state"] if b else "new",
                                            old_r=b["net_r"] if b else None,state=c["state"],
                                            net_r=c["net_r"],reason=c["reason"],replay=url))
    save(root/"summary.csv",summary)
    save(root/"status.csv",status)
    if changes:
        save(root/"changes.csv",changes)
    for scope in ("historical","prospective"):
        for policy in ("execution","forward","spread"):
            rows=[r for r in summary if r["scope"]==scope and r["policy"]==policy]
            if rows:
                print(scope,policy,{k:round(sum(r[k] for r in rows),6) for k in
                                     ("candidates","admitted","closed","wins","losses","net_R","stale")})
    print(Counter((r["scope"],r["policy"],r["control"],r["state"]) for r in changes))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    report(cli.parse_args().root)
