"""Atomic, repeatable ingestion of complete, pinned Midnight studies."""
import argparse
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path

from research_backend.app import db, midnight_history
from research_backend.app.midnight_market import stamp
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_backtest import canonical, digest

SEED = Path(__file__).resolve().parents[2]/"docs/midnight-fvg/learning-seed.json"
FEEDS = {"brokers-mt5":midnight_history.DEMO, "exness":midnight_history.EXNESS,
         "dukascopy":midnight_history.DUKASCOPY}
# Only these fields are visible in the decision-time feature relation.
FEATURES = ("arm","midnight","bias_bars","context","swing","extreme","sweep","hypothesis",
            "reaction","zone","mss","volume","impulse","entry_gap","decision_quote",
            "scan_quote","checkpoints","external_levels","plan","gates","paths","trigger_ids")


def require(condition, why):
    if not condition:
        raise ValueError(why)


def observation(c, pin, feed, partition, cfg):
    symbol,day,side,when = c["symbol"],c["day"],c["branch"],c["decision"]
    session = f"{symbol}/{day}/{pin['workflow']}"
    require(c["feed"]==feed and c["variant"]==pin["workflow"] and c["session"]==session
            and c["partition"]==partition and partition, "Source or partition mismatch")
    d = date.fromisoformat(day)
    require(pin["window"]["start"]<=day<=pin["window"]["end"] and d.weekday()<5 and
            stamp(d,2)<when<stamp(d,5) and when%180==0, "Invalid session cutoff")
    require(c["entry_gap"]["known"]==when and c["mss"]["at"]<=when
            and c["zone"]["known"]<=when and c["swing"]["known"]<=when
            and all(x["at"]<=when and (x["quote"] is None or x["quote"]["ms"]<=x["at"]*1000)
                    for x in c["checkpoints"]), "Future decision evidence")
    replay = f"/?midnight={session}&case={c['id']}&at={when}&run={pin['id']}"
    require(c["replay"]==replay, "Invalid replay provenance")
    events = c["events"]
    states = [e["state"] for e in events]
    final = events[-1]
    require(final["at"]>=when and all(a["at"]<=b["at"] for a,b in zip(events,events[1:])),
            "Noncausal state transition")
    qualified = "qualified" in states
    busy = final["state"]=="unfilled" and final.get("reason") in ("PAIR_BUSY","SESSION_END")
    require(qualified == ("order" in states or busy) and qualified == (final["state"]!="rejected")
            and ("filled" not in states or "order" in states),
            "Inconsistent admission")
    if qualified:
        p = c["plan"]
        sign = 1 if side=="long" else -1
        risk = sign*(p["entry"]-p["stop"])
        require(all(v=="PASS" for v in c["gates"].values()) and c["gates"]
                and c["volume"]["passed"] and c["impulse"]["passed"] and
                0<risk==p["risk"]<=cfg["maximum_risk_points"] and
                cfg["minimum_R"]<=sign*(p["target"]-p["entry"])/risk<=cfg["target_cap_R"] and
                p["size"]["risk_usd"]<=cfg["equity_usd"]*cfg["risk_fraction"] and
                p["spread_risk"]<=cfg["spread_max_risk_fraction"], "Unsafe admitted plan")
    if final["state"]=="closed":
        require("filled" in states and states.index("order")<states.index("filled") and
                final["net_R"]==sign*(final["price"]-p["entry"])/risk, "Unverified realized return")
    else:
        require("net_R" not in final, "Return without close")
    key = (pin["id"], c["id"])
    features = canonical({k:c[k] for k in FEATURES if k in c})
    event_key = f"{symbol}/{when}/{side}"
    return ((*key,event_key,symbol,day,when,side,c["pattern"],partition,features),
            (*key,final["state"],c["first_blocker"],final.get("reason"),final.get("net_R"),
             final["at"],replay,canonical(c)))


def read_run(folder, pin, feed, seed=None):
    receipt = json.loads((folder/"receipt.json").read_bytes())
    require(receipt["pin"]==pin, "Unrecognized research inputs")
    ledger = {}
    for name in ("candidates.jsonl","sessions.jsonl"):
        raw = (folder/name).read_bytes()
        checksum = sha256(raw).hexdigest()
        require(checksum==receipt["outputs"][name]["sha256"], "Changed "+name)
        if seed is not None:
            require(checksum==seed[name] and pin["id"]==seed["id"], "Seed differs from pinned ledger")
        ledger[name] = raw.splitlines()
    rules = rules_for(pin["workflow"])
    cfg = rules["variants"][pin["workflow"]]
    config = digest(dict(rules,variants=cfg))
    start,end = (date.fromisoformat(pin["window"][k]) for k in ("start","end"))
    days = (start+timedelta(days=i) for i in range((end-start).days+1))
    scheduled = {(pair,str(d)) for d in days if d.weekday()<5 for pair in rules["pairs"]}
    root = midnight_history.archive_for(pin)
    manifest = (root/"manifest.json").read_bytes()
    require(sha256(manifest).hexdigest()==pin["quote_manifest_sha256"], "Changed broker manifest")
    source = {(r["symbol"],r["day"]):r.get("sha256") for r in json.loads(manifest)["partitions"]}
    parts = {}
    expected = Counter()
    for line in ledger["sessions.jsonl"]:
        row = json.loads(line)
        key = row["symbol"],row["day"]
        require(key not in parts and row["feed"]==feed and row["config_hash"]==config
                and row["variant"]==pin["workflow"], "Session identity mismatch")
        require(key in source and source[key]==row["partition"], "Unverified session partition")
        parts[key] = row["partition"]
        expected[key] = row["candidates"]
    require(parts.keys()==scheduled, "Incomplete or unexpected broker session window")
    rows = []
    for line in ledger["candidates.jsonl"]:
        c = json.loads(line)
        key = c["symbol"],c["day"]
        require(c["config_hash"]==config and key in parts,"Unknown case configuration")
        rows.append(observation(c,pin,feed,parts[key],cfg))
        expected[key] -= 1
    require(not any(expected.values()), "Missing or duplicate decisions")
    if seed is not None:
        require(len(rows)==seed["observations"], "Seed count mismatch")
    return receipt,rows


def insert(conn, receipt, feed, rows):
    pin = receipt["pin"]
    key = pin["id"]
    checksum = receipt["outputs"]["candidates.jsonl"]["sha256"]
    existing = conn.execute("SELECT receipt FROM midnight_learning_runs WHERE run_id=?", (key,)).fetchone()
    if existing:
        require(json.loads(existing[0])==receipt, "Conflicting run receipt")
        stored = conn.execute("SELECT * FROM midnight_outcomes WHERE run_id=?", (key,))
        require({tuple(r) for r in stored}=={o for _,o in rows}, "Previously imported outcomes differ")
        actual = conn.execute("SELECT * FROM midnight_observations WHERE run_id=?", (key,))
        require({tuple(r) for r in actual}=={r for r,_ in rows}, "Previously imported features differ")
        return 0
    conn.execute("INSERT INTO midnight_learning_runs VALUES (?,?,?,?,?,?)",
                 (key,pin["workflow"],feed,canonical(receipt),checksum,db.utc_now()))
    conn.executemany("INSERT INTO midnight_observations VALUES (?,?,?,?,?,?,?,?,?,?)",(r for r,_ in rows))
    conn.executemany("INSERT INTO midnight_outcomes VALUES (?,?,?,?,?,?,?,?,?)",(r for _,r in rows))
    return len(rows)


def ingest(root, workflow):
    seed = json.loads(SEED.read_bytes()) if workflow=="reference" else {}
    available = {pin["id"]:pin for pin,_ in midnight_history.local_runs() if pin["workflow"]==workflow}
    batch = []
    for folder,feed in FEEDS.items():
        path = root/folder
        pin = json.loads((path/"receipt.json").read_bytes())["pin"]
        require(available.get(pin["id"])==pin and pin.get("quote_feed",midnight_history.DEMO)==feed,
                "Broker or pin is not registered")
        batch.append((feed, *read_run(path,pin,feed,seed[folder] if seed else None)))
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return {feed:insert(conn,receipt,feed,rows) for feed,receipt,rows in batch}


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--workflow", choices=("reference","adaptive"), default="reference")
    args = cli.parse_args()
    db.initialize()
    print(ingest(args.root,args.workflow))
