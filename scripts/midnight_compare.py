"""Compare Midnight workflows and audit sweep invalidations on identical quotes."""
import argparse
from collections import Counter
import csv
from datetime import date, timedelta
import json
from pathlib import Path

import numpy as np

from research_backend.app import midnight_calendar as cal
from research_backend.app.midnight_history import HISTORY, VARIANTS, V5_VARIANTS, V6_VARIANTS, comparison_feed, make_pin
from research_backend.app.midnight_normalized import read_evidence
from research_backend.app.midnight_market import Market, stamp
from research_backend.app.midnight_versions import external_rules
from research_backend.app.strategy_midnight import RULES, rules_for
from scripts.midnight_backtest import canonical, evaluate


def audit_breach(case, ticks):
    """Independently establish the actual bid breach and first crossing from the raw ticks."""
    end = case["events"][-1]["at"]
    arm = case["arm"]
    sign = 1 if case["branch"] == "short" else -1
    left, start, right = ticks[:, 0].searchsorted([(arm-180)*1000, arm*1000, end*1000])
    extreme = int(sign * np.max(sign*ticks[left:start, 1]))
    if extreme != case["sweep"]["extreme"]:
        raise ValueError("Sweep extreme differs from raw ticks")
    excursion = sign*(ticks[start:right, 1]-extreme)
    crosses = np.flatnonzero(excursion > 0)
    if not len(crosses):
        raise ValueError("No actual crossing for " + case["id"])
    ms = int(ticks[start+crosses[0], 0])
    if ms//180000*180 != end-180:
        raise ValueError("Wrong invalidation bar for " + case["id"])
    return dict(first_cross_ms=ms, extension_points=int(np.max(excursion)),
                wick_only=bool(excursion[-1] <= 0), elapsed_seconds=(ms-arm*1000)/1000,
                before_first_reaction=False if case["variant"] in ("context", "normalized") else end < ((arm+899)//900+1)*900,
                next_bar=end==arm+180, extreme=extreme)


def event_signature(cases, close):
    return [(c["branch"], c["arm"], c["decision"], c.get("plan"),
             [e for e in c["events"] if e["at"] >= c["decision"]])
            for c in cases if c.get("decision") and c["decision"] < close]


def summary_rows(sessions):
    """One row per model and pair, plus combined counts and the timing control."""
    groups = {}
    for row in sessions:
        for symbol in (row["symbol"], "Both"):
            key = (row["variant"], symbol)
            stats = groups.setdefault(key, Counter())
            stats.update(row["states"])
            stats.update(sessions=1, complete=int(row["complete"]), candidates=row["candidates"],
                         decisions=row["decisions"], news_unknown=row["blockers"].get("UNKNOWN_CALENDAR", 0),
                         late=row["blockers"].get("INSUFFICIENT_SESSION_TIME", 0), net_R=row["net_R"])
    for (model, symbol), stats in groups.items():
        yield dict(model=model, symbol=symbol, sessions=stats["sessions"], complete=stats["complete"],
                   candidates=stats["candidates"], calendar_unknown=stats["news_unknown"],
                   late=stats["late"], admitted_sweeps=stats["swept"] if model != "strict" else None,
                   invalidated=stats["invalidated"], armed=stats["armed"], m3_breaks=stats["mss"],
                   decisions=stats["decisions"], qualified=stats["qualified"], orders=stats["order"],
                   fills=stats["filled"], closed=stats["closed"],
                   net_R=round(stats["net_R"], 6) if stats["closed"] else None)


def compare(data, out, start, end, *, v5=False, v6=False):
    if start > end:
        raise ValueError("Start must not be after end")
    manifest_bytes = (data/"manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    feed = comparison_feed(manifest)
    calendar = cal.load_calendar(data/"calendar.json")
    manifest_sha = cal.sha(manifest_bytes)
    variants = V6_VARIANTS if v6 else V5_VARIANTS if v5 else VARIANTS
    m1_sha = m1_evidence = None
    if v5 or v6:
        raw = (data/"verified-m1.json").read_bytes()
        m1_sha = cal.sha(raw)
        m1_evidence = read_evidence(raw, feed, manifest_sha)
    pins = {v:make_pin(manifest_sha, calendar, v, start, end, feed=feed, m1_sha=m1_sha) for v in variants}
    dates = [start+timedelta(days=i) for i in range((end-start).days+1)
             if (start+timedelta(days=i)).weekday() < 5]
    if not dates:
        raise ValueError("Select at least one weekday")
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("Choose a new comparison directory")
    counts = Counter()
    legacy = external_rules(RULES, legacy=True)
    with (out/"sessions.jsonl").open("w", encoding="utf8", newline="") as sessions, \
         (out/"candidates.jsonl").open("w", encoding="utf8", newline="") as candidates, \
         (out/"breaches.csv").open("w", encoding="utf8", newline="") as breaches:
        writer = None
        for symbol in RULES["pairs"]:
            market = Market(data, manifest, symbol, rollover=True, verified_minutes=m1_evidence)
            for day in dates:
                if str(day) not in market.parts:
                    raise ValueError(f"Missing partition entry for {symbol} on {day}")
                close = stamp(day, RULES["end_hour"])
                ticks = market.load(day)[0]
                checks = {}
                for v in (*variants, "prior_v3"):
                    variant = "external" if v == "prior_v3" else v
                    rules = legacy if v == "prior_v3" else rules_for(v)
                    s, cases = evaluate(market, symbol, day, "comparison", rules, variant, close+60, calendar)
                    pin = pins.get(v)
                    # Identify the actual replay archive without altering the frozen model config.
                    s["feed"] = feed
                    s["variant"] = v
                    if pin:
                        s["replay"] += "&run="+pin["id"]
                    else:
                        s.pop("replay", None)
                    states = Counter(e["state"] for c in cases for e in c["events"])
                    s["states"] = dict(states)
                    s["net_R"] = sum(e["net_R"] for c in cases for e in c["events"] if e["state"]=="closed")
                    s["blockers"] = dict(Counter(c["first_blocker"] for c in cases if c["first_blocker"]))
                    s["decisions"] = sum("decision" in c for c in cases)
                    if v == "strict":
                        segments = cal.calendar_segments(calendar, (symbol[:3], symbol[3:]), stamp(day,2), close, 30)
                        s["unknown_seconds"] = sum(x["end"]-x["start"] for x in segments if x["status"]=="UNKNOWN_CALENDAR")
                    sessions.write(canonical(s)+"\n")
                    counts[v] += 1
                    for c in cases:
                        c["feed"] = feed
                        c["variant"] = v
                        if pin:
                            at = c.get("decision", c["events"][-1]["at"])
                            c["replay"] = f"/?midnight={c['session']}&case={c['id']}&at={at}&run={pin['id']}"
                        else:
                            c.pop("replay", None)
                        if v in ("external", "prior_v3", "context", "normalized") and c["first_blocker"] in ("SWEEP_EXTREME_BREACHED", "ARM_EXTREME_BREACHED"):
                            evidence = audit_breach(c, ticks)
                            record = dict(model=v, symbol=symbol, day=str(day), side=c["branch"], case_id=c["id"],
                                          arm=c["arm"], reference=c["hypothesis"]["level"], reason=c["first_blocker"], **evidence)
                            if writer is None:
                                writer = csv.DictWriter(breaches, fieldnames=list(record))
                                writer.writeheader()
                            writer.writerow(record)
                        candidates.write(canonical(c)+"\n")
                    if variant == "external":
                        checks[v] = event_signature(cases, close)
                if checks["external"] != checks["prior_v3"]:
                    raise ValueError(f"Executable setup changed for {symbol} on {day}")
                if day.day <= 3 and day.month in (1,7):
                    print(symbol, day, counts["external"], flush=True)
    with (out/"sessions.jsonl").open(encoding="utf8") as source:
        summary = list(summary_rows(json.loads(line) for line in source))
    with (out/"summary.csv").open("w", encoding="utf8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    hashes = {p.name:cal.sha(p.read_bytes()) for p in out.iterdir() if p.is_file()}
    files = [Path(__file__), Path(__file__).with_name("midnight_backtest.py")]
    files += sorted(cal.RULES_PATH.parent.glob("midnight_*.py"))
    files.extend(cal.RULES_PATH.with_name(n) for n in ("strategy_midnight.py", "fvg.py", "pivots.py"))
    receipt = dict(start=str(start), end=str(end), feed=manifest["feed"], pins=pins, sessions=counts,
                   original_v3_pricing_parity=True, outputs=hashes,
                   evaluator_sha256={p.name:cal.sha(p.read_bytes()) for p in files})
    (out/"receipt.json").write_text(json.dumps(receipt, sort_keys=True, indent=2)+"\n", encoding="utf8")
    print(counts)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data", type=Path, default=HISTORY)
    cli.add_argument("--out", type=Path)
    cli.add_argument("--start", type=date.fromisoformat, required=True)
    cli.add_argument("--end", type=date.fromisoformat, required=True, help="Last NY day, inclusive")
    cli.add_argument("--v6", action="store_true", help="Include V5 and the M15/M3 reference workflow")
    cli.add_argument("--v5", action="store_true", help="Include verified prior M1 and normalized volume")
    args = cli.parse_args()
    compare(args.data, args.out or args.data/("comparison-v6" if args.v6 else "comparison-v5" if args.v5 else "comparison"), args.start, args.end, v5=args.v5, v6=args.v6)
