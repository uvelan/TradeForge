"""Reproduce the MyTreade comparison without a server or broker connection."""
import argparse
import csv
from datetime import date, datetime, UTC
from pathlib import Path

from research_backend.app.three_candle_backtest import InsufficientCoverage, Study, backtest
from research_backend.app.three_candle_crt import FRAMES, VERSION
from research_backend.app.crt_entries import VERSION as ZONE_VERSION


def utc(seconds):
    return datetime.fromtimestamp(seconds, UTC).isoformat() if seconds is not None else ""


def price(units):
    return f"{units/100000:.5f}" if units is not None else ""


def ledger(case):
    return dict(fx_date=case["session"], c3_utc=utc(case["start"]), side=case["direction"],
                key_utc=utc(case["key_time"]), key=price(case["key"]),
                c1_utc=utc(case["first"]["t"]), c1_low=price(case["first"]["l"]),
                c1_high=price(case["first"]["h"]), c2_utc=utc(case["raid"]["t"]),
                c2_low=price(case["raid"]["l"]), c2_high=price(case["raid"]["h"]),
                c2_close=price(case["raid"]["c"]), level_utc=utc(case.get("level_time")),
                confirmation_utc=utc(case.get("confirmed")), limit=price(case.get("entry")),
                stop=price(case["stop"]), target=price(case["target"]), fill_ms=case.get("fill_ms"),
                spread_points=case.get("spread"), exit_ms=case.get("exit_ms"),
                exit_price=price(case.get("exit_price")), outcome=case["status"],
                pips=case["points"]/10 if "points" in case else None, r=case.get("r"))


def zone_evidence(case):
    zone = case.get("zone", {})
    return dict(confirm_price=price(case.get("confirmation_price", case.get("entry"))),
                armed_utc=utc(case.get("armed", case.get("confirmed") if "entry" in case else None)),
                source_utc=utc(zone.get("source")), impulse_utc=utc(zone.get("impulse")),
                formed_utc=utc(zone.get("formed")), failed_utc=utc(zone.get("failed")),
                lower=price(zone.get("lower")), upper=price(zone.get("upper")),
                gap_low=price(zone.get("gap_low")), gap_high=price(zone.get("gap_high")),
                structure=zone.get("structure"), structure_utc=utc(zone.get("structure_time")),
                failure_break=zone.get("failure_break"))


def branches(result):
    for mode, baseline in result["branches"].items():
        yield mode, "LEVEL", baseline
        for kind, branch in result.get("entries", {}).get(mode, {}).items():
            yield mode, kind, branch


def report(start, end, phase2=False, phase3=False, m1=False):
    summaries, attempts = [], []
    for broker in ("mt5", "exness"):
        for pair in ("GBPUSD", "AUDUSD"):
            for frames in FRAMES:
                if m1 and frames != "H4/M15":
                    continue
                study = Study(broker=broker, symbol=pair, frames=frames, start=start, end=end,
                              phase2=phase2, phase3=phase3, child_frame="M1" if m1 else None)
                identity = dict(version=VERSION, broker=broker, symbol=pair, frames=frames,
                                start=start.isoformat(), end=end.isoformat())
                try:
                    result = backtest(study)
                except InsufficientCoverage:
                    summaries.append(dict(**identity, status="insufficient coverage"))
                    continue
                for mode, kind, branch in branches(result):
                    key = dict(**identity, confirmation=mode)
                    if phase2:
                        key.update(entry_model=kind, zone_version=ZONE_VERSION if kind != "LEVEL" else None)
                    if phase3:
                        confluence(result, key, mode, kind, branch, summaries, attempts)
                        continue
                    closed = [c for c in branch["cases"] if "r" in c]
                    metrics = {k:v for k,v in branch["summary"].items() if k != "outcomes"}
                    if phase2 and kind == "LEVEL":
                        metrics["armed"] = metrics["confirmed"] - branch["summary"]["outcomes"].get("invalid_geometry", 0)
                    sensitivity = sum(c["r"]-5/c["risk_points"] for c in closed)
                    summaries.append(dict(**key, status="complete", **result["coverage"], **metrics,
                                          r_less_half_pip=sensitivity,
                                          manifest_sha256=result["manifest_sha256"]))
                    attempts.extend(dict(**key, **ledger(c), **(zone_evidence(c) if phase2 else {}))
                                    for c in branch["cases"])
    return summaries, attempts


def confluence(result, key, mode, kind, original, summaries, attempts):
    peer = result["peer"]
    for name, model in result["confluence"].items():
        branch = model[mode][kind]
        stats = branch["summary"]
        paired = name in ("SMT", "BOTH")
        fields = dict(**key, strategy=name, child="" if name == "SMT" else result["child_frame"],
                      peer=peer["symbol"] if paired else "")
        summaries.append(dict(**fields, status="complete", model=result["confluence_version"],
                              **result["coverage"], baseline_closed=original["summary"]["closed"],
                              baseline_net_r=original["summary"]["net_r"],
                              **{k:v for k,v in stats.items() if k != "outcomes"},
                              r_less_half_pip=sum(c["r"]-5/c["risk_points"] for c in branch["cases"] if "r" in c),
                              peer_gaps=stats["outcomes"].get("peer_gap", 0),
                              clock_mismatches=stats["outcomes"].get("clock_mismatch", 0),
                              manifest_sha256=result["manifest_sha256"], peer_sha256=peer.get("sha256") if paired else None))
        for case, base in zip(branch["cases"], original["cases"], strict=True):
            event = case.get("smt", {}).get("event", {})
            attempts.append(dict(broker=key["broker"], symbol=key["symbol"], frames=key["frames"],
                                 confirmation=mode, entry_model=kind, strategy=name, c3_utc=utc(case["start"]),
                                 side=case["direction"], original=base["status"], original_r=base.get("r"),
                                 smt_id=event.get("id"), smt_utc=utc(event.get("confirmed_at")),
                                 middle_utc=utc(base.get("confirmed")), range_gap=utc(case.get("range_gap", {}).get("formed")),
                                 parent=case.get("parent_zone", {}).get("kind"), touch_utc=utc(case.get("touched")),
                                 confirmation_utc=utc(case.get("confirmed")), armed_utc=utc(case.get("armed")),
                                 limit=price(case.get("entry")), fill_ms=case.get("fill_ms"), exit_ms=case.get("exit_ms"),
                                 outcome=case["status"], r=case.get("r")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for summary and case CSVs")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2024, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 15))
    parser.add_argument("--phase2", action="store_true", help="Compare the four zone entries against each baseline")
    parser.add_argument("--phase3", action="store_true", help="Compare SMT and child entries against Phases 1 and 2")
    parser.add_argument("--m1", action="store_true", help="Run Phase 3 H4/M15 with the written M1 child")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output directory")
    phase3 = args.phase3 or args.m1
    summaries, cases = report(args.start, args.end, args.phase2 or phase3, phase3, args.m1)
    args.output.mkdir(parents=True)
    for table, rows in (("summary", summaries), ("cases", cases)):
        with (args.output / (table+".csv")).open("x", encoding="utf8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(dict.fromkeys(k for row in rows for k in row)),
                                    lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    print(f"{len(summaries)} results and {len(cases)} attempts in {args.output}")


if __name__ == "__main__":
    main()
