"""Offline comparison of independent raw NSE checks. No scheduled orders or native decisions in worker inputs.

Run from the project root with python -m scripts.research_lean --python PY312 --dotnet DOTNET.
Both workers run one daily book per symbol, in integer paise. One synthetic share enters
at the next trade close and exits fifteen minutes later. The final thirty minutes are
reserved. No partial share, queue model, executable quote, spread or slippage is inferred.
"""

import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DLL = ROOT / "tools/LeanCheck/bin/Release/net10.0/LeanCheck.dll"
FIELDS = ("signal", "cutoff_ms", "side", "quantity", "entry_ms", "price", "exit_ms", "exit_price", "state", "fee", "balance")


def fixture(day="2025-01-06", minutes=105):
    start = int(datetime.fromisoformat(day + "T09:15:00+05:30").timestamp() * 1000)
    end = start + minutes * 60000
    bars = [[start + i * 60000, 10000, 10010, 9990, 10000, 100] for i in range(minutes)]
    for i in range(minutes):
        if i % 30 >= 25:
            bars[i][5] = 120
    for i, close in [(29, 10020), (30, 10013), (45, 10030), (59, 9980), (60, 9988), (75, 9973), (89, 9960)]:
        if i < minutes:
            bars[i][2:5] = [max(close, 10010), min(close, 9990), close]
    return dict(symbol="TFSYN", day=day, start=start, end=end, open_ist="09:15",
                close_ist=datetime.fromtimestamp(end / 1000, timezone(timedelta(hours=5, minutes=30))).strftime("%H:%M"),
                closed=False, actions=[], bars=bars,
                fees=[dict(first="2025-01-01", until="2025-01-07", paise=2),
                      dict(first="2025-01-07", until="2025-02-01", paise=3)])


def cases():
    regular = fixture()
    yield "breakouts", regular
    yield "short", fixture(minutes=61)
    yield "holiday", dict(regular, closed=True, bars=[])
    yield "fee_change", fixture(day="2025-01-07")
    yield "action", dict(regular, actions=[regular["day"]])
    for label, i in [("gap", 5), ("missing_entry", 30), ("missing_exit", 45)]:
        altered = fixture(minutes=135) if label == "missing_exit" else deepcopy(regular)
        del altered["bars"][i]
        yield label, altered
    for label, i, volume in [("zero_volume", 30, 0), ("thin", 28, 99)]:
        altered = deepcopy(regular)
        altered["bars"][i][5] = volume
        if label == "thin":
            altered["bars"][29][5] += 21
        yield label, altered


def first_difference(expected, observed):
    """Compare decisions before fills. Preserve actual missing fields and row counts."""
    for fields in (FIELDS[:3], FIELDS[3:]):
        for i in range(max(len(expected), len(observed))):
            if i >= min(len(expected), len(observed)):
                return dict(window=i, field="row_count", expected=len(expected), observed=len(observed))
            for field in fields:
                a, b = expected[i], observed[i]
                if field not in a or field not in b or type(a[field]) is not type(b[field]) or a[field] != b[field]:
                    return dict(window=i, field=field, expected=a.get(field), observed=b.get(field))
    return None


def run(cmd, raw):
    result = subprocess.run(cmd, input=json.dumps(raw), capture_output=True, text=True, timeout=45, check=True)
    report = json.loads(result.stdout.strip().splitlines()[-1])
    if report["order_authority"] is not False or report["promotion"] != "BLOCKED":
        raise ValueError("Unexpected worker authority")
    return report


def compare(python, dotnet):
    for name, job in cases():
        a = run([python, "-I", ROOT / "scripts/research_nautilus.py"], job)
        b = run([dotnet, DLL, "--raw"], job)
        yield dict(case=name, nautilus=a["version"], lean=b["version"], windows=len(a["rows"]),
                   difference=first_difference(a["rows"], b["rows"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", required=True)
    parser.add_argument("--dotnet", default="dotnet")
    args = parser.parse_args()
    failed = False
    for report in compare(args.python, args.dotnet):
        print(json.dumps(report))
        failed |= report["difference"] is not None
    raise SystemExit(int(failed))
