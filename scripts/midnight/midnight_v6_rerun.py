"""Run the adaptive policy or reconcile its frozen reference on identical inputs."""
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
import argparse
import json
from pathlib import Path

from research_backend.app.midnight_calendar import load_calendar
from research_backend.app.midnight_history import HISTORY, comparison_feed, make_pin
from research_backend.app.midnight_market import Market, stamp
from research_backend.app.midnight_normalized import read_evidence
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_backtest import canonical, evaluate
from scripts.midnight_compare import summary_rows
from scripts.midnight_reference_audit import save


def report(out, pin, results, summary):
    # These archives contain prices only. Do not infer historical connectivity
    # from the current terminal or from quotes on another broker.
    cancellations = []
    with (out/"candidates.jsonl").open() as ledger:
        for c in map(json.loads, ledger):
            for event in c["events"]:
                if event.get("reason") == "STALE_QUOTE":
                    cancellations.append(dict(feed=c["feed"], symbol=c["symbol"], day=c["day"], case=c["id"],
                        expired_ms=event["ms"], last_quote_ms=event["last_quote_ms"],
                        limit_ms=event["max_age_ms"], quote="STALE", connectivity="UNKNOWN",
                        reason="NO_ARCHIVED_HEARTBEAT", replay=c["replay"]))
    if cancellations:
        save(out/"cancellations.csv", cancellations)
    receipt = dict(pin=pin,outputs=results,summary=summary,heartbeat_evidence="NOT_RECORDED",
                   stale_cancellations=len(cancellations))
    (out/"receipt.json").write_text(json.dumps(receipt,indent=2))


def rerun(data, prior, out, *, adaptive=False):
    previous = json.loads((prior/"receipt.json").read_bytes())
    manifest_raw = (data/"manifest.json").read_bytes()
    manifest = json.loads(manifest_raw)
    feed = comparison_feed(manifest)
    digest = sha256(manifest_raw).hexdigest()
    raw = (data/"verified-m1.json").read_bytes()
    evidence = read_evidence(raw, feed, digest)
    calendar = load_calendar(data/"calendar.json")
    start,end = (date.fromisoformat(previous[k]) for k in ("start","end"))
    pin = make_pin(digest,calendar,"reference",start,end,feed=feed,m1_sha=sha256(raw).hexdigest())
    if pin != previous["pins"]["reference"]:
        raise ValueError("V6 broker, calendar, rules or M1 evidence changed")
    variant = "adaptive" if adaptive else "reference"
    if adaptive:
        pin = make_pin(digest,calendar,variant,start,end,feed=feed,m1_sha=sha256(raw).hexdigest())
    out.mkdir(exist_ok=True, parents=True)
    if any(out.iterdir()):
        raise ValueError("Use a new output directory")
    rules = rules_for(variant)
    with (out/"sessions.jsonl").open("wb") as sessions, (out/"candidates.jsonl").open("wb") as cases:
        for symbol in rules["pairs"]:
            market = Market(data,manifest,symbol,rollover=True,verified_minutes=evidence)
            for offset in range((end-start).days+1):
                day = start+timedelta(days=offset)
                if day.weekday()>4:
                    continue
                if str(day) not in market.parts:
                    raise ValueError("Missing partition record")
                s, cs = evaluate(market,symbol,day,"comparison",rules,variant,stamp(day,5)+60,calendar)
                events = [event for c in cs for event in c["events"]]
                s.update(feed=feed,states=dict(Counter(e["state"] for e in events)),
                         net_R=sum(e["net_R"] for e in events if e["state"]=="closed"),
                         blockers=dict(Counter(c["first_blocker"] for c in cs if c["first_blocker"])),
                         decisions=sum("decision" in c for c in cs))
                s["replay"] += "&run="+pin["id"]
                sessions.write((canonical(s)+"\n").encode())
                for c in cs:
                    c["feed"] = feed
                    c["replay"] = f"/?midnight={c['session']}&case={c['id']}&at={c['decision']}&run={pin['id']}"
                    cases.write((canonical(c)+"\n").encode())
            print(feed,symbol,flush=True)
    with (out/"sessions.jsonl").open() as source:
        summary = list(summary_rows(json.loads(line) for line in source))
    save(out/"summary.csv",summary)
    results = {}
    for name in ("sessions.jsonl","candidates.jsonl"):
        new = sha256((out/name).read_bytes()).hexdigest()
        if adaptive:
            results[name] = dict(sha256=new)
            continue
        full,old = sha256(),sha256()
        with (prior/name).open("rb") as f:
            for line in f:
                full.update(line)
                if b'"variant":"reference"' in line:
                    old.update(line)
        if full.hexdigest() != previous["outputs"][name]:
            raise ValueError("Prior receipt mismatch")
        results[name] = dict(sha256=new,previous=old.hexdigest(),identical=new==old.hexdigest())
    report(out, pin, results, summary)
    print(results,summary)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("broker",choices=["brokers-mt5","exness","dukascopy"])
    cli.add_argument("prior",type=Path)
    cli.add_argument("out",type=Path)
    cli.add_argument("--adaptive", action="store_true", help="Run unified discovery and risk policy")
    args = cli.parse_args()
    rerun(HISTORY/args.broker,args.prior/args.broker,args.out/args.broker,adaptive=args.adaptive)
