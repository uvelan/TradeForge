"""Compare CRT Phases 2 and 3 with the New York reversal using verified archives."""
import argparse
import csv
from datetime import UTC, date, datetime
import gzip
import json
from pathlib import Path

from research_backend.app.three_candle_backtest import (
    DEMO, EXNESS, Study, CostStudy, NewYorkStudy, backtest, phase7_backtest, ny_backtest,
)
from research_backend.app.crt_peers import PEERS
from research_backend.app.three_candle_crt import summarize


PAIRS = ("EURUSD", "NZDUSD", "GBPUSD", "AUDUSD")
FEEDS = {"mt5": "MetaQuotes", "exness": "Exness"}
NY_MODES = ("NY-intrabar", "NY-close")
SPECS = {"P2": dict(frames="D1/H1"),
         "P3": dict(frames="H4/M15", phase3=True, child_frame="M1")}


def run_pair(broker, symbol, start, end, cost, *, phase7=False, ny_reversal=False, rules=None):
    record = {}
    for phase, options in SPECS.items():
        request = Study(broker=broker, symbol=symbol, start=start, end=end,
                        phase2=True, extra_cost_points=cost, **options)
        run = backtest(request)
        selected = (run["entries"]["CISD"]["IFVG"] if phase == "P2"
                    else run["confluence"]["MTF"]["MSS"]["FVG"])
        record[phase] = {k: run[k] for k in ("request", "feed", "coverage", "policy",
                                             "version", "zone_version", "manifest_sha256")}
        if phase == "P3":
            record[phase]["confluence_version"] = run["confluence_version"]
        record[phase].update(selected)
        summary = selected["summary"]
        print(broker, symbol, phase, run["coverage"], summary["closed"],
              summary["net_r"], flush=True)
    if ny_reversal:
        result = ny_backtest(NewYorkStudy(broker=broker, symbol=symbol, start=start, end=end,
                                         extra_cost_points=cost, **(rules or {})))
        record["P7"] = result.pop("reference")
        variants = result.pop("variants")
        for mode, row in variants.items():
            record["NY-"+mode] = dict(result, variant=mode, **row)
            print(broker, symbol, "NY", mode, row["summary"], flush=True)
    elif phase7:
        request = CostStudy(broker=broker, symbol=symbol, start=start, end=end, extra_cost_points=cost)
        record["P7"] = phase7_backtest(request)
        print(broker, symbol, "P7", record["P7"]["summary"], flush=True)
    for key in ("feed", "manifest_sha256"):
        if len({study[key] for study in record.values()}) != 1:
            raise ValueError("Archive changed during comparison")
    return record


def metrics(fills):
    closed = sorted((c for c in fills if "r" in c), key=lambda c: (c["exit_ms"], c["fill_ms"]))
    result = dict(closed=len(closed), unresolved=len(fills)-len(closed))
    if not closed:
        return result
    stats = summarize(closed)
    # Count concurrent verified positions, treating exits at a timestamp before new entries.
    active = []
    peak = overlap = 0
    for c in sorted(closed, key=lambda c: c["fill_ms"]):
        active = [end for end in active if end > c["fill_ms"]]
        overlap += bool(active)
        active.append(c["exit_ms"])
        peak = max(peak, len(active))

    def recost(points):
        return sum((c.get("gross_points", c["points"])-points)/c["risk_points"] for c in closed)

    return dict(**result, net_r=stats["net_r"], mean_r=stats["net_r"]/len(closed),
                win_pct=stats["win_pct"], max_dd_r=stats["drawdown_r"],
                profit_factor=stats["profit_factor"], spread_only_r=recost(0),
                extra_one_pip_r=recost(10), net_pips=stats["pips"],
                without_best_r=stats["net_r"]-max(c["r"] for c in closed),
                overlapping_entries=overlap, peak_positions=peak)


def save_table(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        writer.writeheader()
        writer.writerows(rows)


def validate_ny_pair(results):
    """Only execution timing and subsequent outcomes may differ between variants."""
    intrabar, close = (results[key] for key in NY_MODES)
    for key in ("version", "policy", "coverage"):
        if intrabar[key] != close[key]:
            raise ValueError(f"Different New York {key} between entry rules")
    sessions = intrabar["coverage"]["sessions"]
    if any(len(row["cases"]) != sessions for row in (intrabar, close)):
        raise ValueError("Incomplete New York comparison")
    fields = ("session", "start", "direction", "reference", "raid", "h4", "daily_sweep",
              "intermediate", "sweep", "smt", "trigger", "level_time", "break_level",
              "entry", "zone", "stop", "target")
    seen = set()
    for a, b in zip(intrabar["cases"], close["cases"], strict=True):
        if a["session"] in seen or any(a.get(k) != b.get(k) for k in fields):
            raise ValueError(f"Unmatched New York setup on {a['session']}")
        seen.add(a["session"])
        for case in (a, b):
            if "fill_ms" in case and case["fill_ms"] <= case["armed_ms"]:
                raise ValueError(f"New York fill must follow its decision on {case['session']}")


def report(folder, *, phase7=False, ny_reversal=False):
    """Combine independent one-R signals chronologically, keeping brokers separate."""
    ledger, summary, annual = [], [], []
    period = None
    rules = None
    models = None
    for broker, feed in FEEDS.items():
        trades = []
        manifests = {}
        peers = {}
        for pair in PAIRS:
            with gzip.open(folder / f"{feed}-{pair}.json.gz", "rt", encoding="utf-8") as f:
                results = json.load(f)
            # Infer once for the whole report. Never discard a stored strategy
            # or combine two-phase inputs with three-phase inputs.
            if models is None:
                if ny_reversal or set(NY_MODES).intersection(results):
                    models = ("P2", "P3", "P7", *NY_MODES)
                else:
                    models = ("P2", "P3", "P7") if phase7 or "P7" in results else ("P2", "P3")
            if set(results) != set(models):
                raise ValueError(f"Inconsistent phases for {feed} {pair}. Expected {', '.join(models)}")
            if len({results[m]["manifest_sha256"] for m in models}) != 1:
                raise ValueError(f"Different quote archives for {feed} {pair}")
            if "NY-close" in models:
                validate_ny_pair(results)
            manifests[pair] = results["P2"]["manifest_sha256"]
            for model in models:
                study = results[model]
                req = study["request"]
                window = req["start"], req["end"], req["extra_cost_points"]
                inputs = dict(broker=broker, symbol=pair, start=window[0], end=window[1],
                              extra_cost_points=window[2])
                if model == "P7" or model in NY_MODES:
                    if model in NY_MODES and rules is None:
                        rules = NewYorkStudy(**req).model_dump(exclude=set(CostStudy.model_fields))
                    expected = NewYorkStudy(**inputs, **rules) if model in NY_MODES else CostStudy(**inputs)
                    if model in NY_MODES and study["variant"] != model.removeprefix("NY-"):
                        raise ValueError("Wrong New York entry rule")
                    if study["peer"] != PEERS[pair]:
                        raise ValueError(f"Wrong {model} peer")
                    if study["peer"] in peers and peers[study["peer"]] != study["peer_manifest_sha256"]:
                        raise ValueError("Inconsistent peer history between strategies")
                    peers[study["peer"]] = study["peer_manifest_sha256"]
                else:
                    expected = Study(**inputs, phase2=True, **SPECS[model])
                if ((period and period != window) or type(expected)(**req) != expected
                        or study["feed"] != (DEMO if broker == "mt5" else EXNESS)):
                    raise ValueError("Inconsistent study inputs")
                period = window
                for case in study["cases"]:
                    if "fill_ms" not in case:
                        continue
                    trades.append(dict(case, pair=pair, model=model))
                    row = dict(feed=feed, pair=pair, model=model, cost_points=window[2])
                    for key in ("session", "direction", "status", "entry", "stop", "target", "exit_price",
                                "spread", "risk_points", "gross_points", "points", "r"):
                        row[key] = case.get(key)
                    if not window[2]:
                        row["gross_points"] = row["points"]
                    if model == "P7" or model in NY_MODES:
                        armed_ms = case.get("armed_ms", case["armed"]*1000)
                        row.update(trigger=case["trigger"], peer=study["peer"],
                                   armed_utc=datetime.fromtimestamp(armed_ms/1000, UTC).isoformat())
                        if model in NY_MODES:
                            row.update(break_level=case["break_level"], daily_sweep=case["daily_sweep"],
                                       retest=case["zone"].get("kind", "level"))
                    for key in ("fill_ms", "exit_ms"):
                        row[key] = case.get(key)
                        row[key.replace("_ms", "_utc")] = (datetime.fromtimestamp(case[key]/1000, UTC).isoformat()
                                                            if key in case else None)
                    ledger.append(row)
        if "P7" in models and peers != manifests:
            raise ValueError("New York peer history differs from primary history")
        start, end, cost = period
        for pair in (*PAIRS, "All"):
            # The two New York variants replay the same opportunity. Never pool them.
            for model in (models if "NY-close" in models else (*models, "Combined")):
                group = [c for c in trades if pair in ("All", c["pair"]) and model in ("Combined", c["model"])]
                label = dict(feed=feed, pair=pair, strategy=model, cost_points=cost)
                if model in NY_MODES:
                    label.update(rules)
                summary.append(dict(**label, start=start, end=end, **metrics(group)))
                first = anniversary = date.fromisoformat(start)
                while first.isoformat() <= end:
                    # The four-pair study uses anniversary years, with a possible short final block.
                    try:
                        following = anniversary.replace(year=first.year+1)
                    except ValueError:  # February 29
                        following = date(first.year+1, 3, 1)
                    subset = [c for c in group if first.isoformat() <= c["session"] < following.isoformat()]
                    annual.append(dict(**label, year_start=first.isoformat(), **metrics(subset)))
                    first = following
    save_table(folder.parent / "summary.csv", summary)
    save_table(folder.parent / "annual.csv", annual)
    save_table(folder.parent / "fills.csv", sorted(ledger, key=lambda r: (r["feed"], r["fill_ms"])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--broker", choices=FEEDS)
    mode.add_argument("--report", action="store_true", help="Summarize both completed feeds")
    parser.add_argument("--pairs", choices=PAIRS, nargs="+", default=PAIRS)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2021, 12, 18))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 17))
    parser.add_argument("--cost-points", type=int, default=5, help="Extra round-trip points (10 per pip)")
    parser.add_argument("--phase7", action="store_true",
                        help="Run Phase 7 or require it when reporting. Reports include all saved phases.")
    parser.add_argument("--ny-reversal", action="store_true", help="Compare P2, P3, P7 and both New York entry rules separately")
    parser.add_argument("--require-daily", action="store_true", help="Require a previous-day sweep")
    parser.add_argument("--level-only", action="store_true", help="Retest the broken level even if a fresh FVG exists")
    parser.add_argument("--smt-reference", choices=("hourly", "session"))
    parser.add_argument("--first-hour", type=int, choices=(6, 7))
    args = parser.parse_args()
    if (args.require_daily or args.level_only or args.smt_reference or args.first_hour) and (
            not args.ny_reversal or args.report):
        parser.error("New York settings apply to --broker runs with --ny-reversal. Reports read saved settings.")
    if args.report:
        report(args.output, phase7=args.phase7, ny_reversal=args.ny_reversal)
        return
    args.output.mkdir(exist_ok=True, parents=True)
    rules = dict(require_daily=args.require_daily, use_fvg=not args.level_only,
                 smt_reference=args.smt_reference or "hourly",
                 first_hour=args.first_hour or (7 if args.smt_reference=="session" else 6))
    for symbol in args.pairs:
        path = args.output / f"{FEEDS[args.broker]}-{symbol}.json.gz"
        if path.exists():
            raise FileExistsError(path)
        record = run_pair(args.broker, symbol, args.start, args.end, args.cost_points,
                          phase7=args.phase7, ny_reversal=args.ny_reversal, rules=rules)
        with gzip.open(path, "xt", encoding="utf-8") as f:
            json.dump(record, f, allow_nan=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
