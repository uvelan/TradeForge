"""Reproduce the session and integrated research tables without a broker connection."""
import argparse
import csv
from datetime import date
from pathlib import Path

from research_backend.app.three_candle_backtest import InsufficientCoverage, Study, backtest, session_backtest


def metrics(result, row):
    s = row["summary"]
    return dict(feed=result["feed"], symbol=result["request"]["symbol"],
                start=result["request"]["start"], end=result["request"]["end"],
                **{k:v for k,v in row.items() if k not in ("summary","cases")},
                **{k:v for k,v in s.items() if k != "outcomes"},
                gaps=sum(s["outcomes"].get(k,0) for k in ("data_gap","missing_reference")),
                unresolved=s["outcomes"].get("unresolved_fill",0),
                manifest=result["manifest_sha256"])


def report(study):
    try:
        result = session_backtest(study)
    except InsufficientCoverage:
        yield dict(feed=study.broker, symbol=study.symbol, start=study.start.isoformat(),
                   end=study.end.isoformat(), model="insufficient coverage")
        return
    for row in result["studies"]:
        yield metrics(result, row)


def integrated(study):
    for frames, child in (("H4/M15","M3"), ("H4/M15","M1"), ("D1/H1","M5")):
        request = Study(**{**study.model_dump(), "frames":frames, "child_frame":child,
                           "phase2":True, "phase3":True, "expanded":True})
        try:
            result = backtest(request)
        except InsufficientCoverage:
            yield dict(feed=study.broker, symbol=study.symbol, frames=frames, child=child,
                       start=study.start.isoformat(), end=study.end.isoformat(), model="insufficient coverage")
            continue
        for mode, rows in result["comparisons"].items():
            models = {"Phase 1 level":result["branches"][mode],
                      "Phase 2 FVG":result["entries"][mode]["FVG"],
                      **{name+" FVG":group[mode]["FVG"] for name,group in result["confluence"].items()},
                      **rows}
            for name, row in models.items():
                yield metrics(result, dict(row, frames=frames, child=child, mode=mode, model=name,
                                           peer_manifest=result["peer"].get("sha256")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--integrated", action="store_true")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2024,1,1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026,12,15))
    args = parser.parse_args()
    rows = []
    for broker in ("mt5","exness"):
        for symbol in ("GBPUSD","AUDUSD"):
            study = Study(symbol=symbol, broker=broker, start=args.start, end=args.end, frames="H4/M15")
            rows.extend(integrated(study) if args.integrated else report(study))
            print(broker, symbol, len(rows), flush=True)
    with args.output.open("x", encoding="utf8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(dict.fromkeys(k for row in rows for k in row)),
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
