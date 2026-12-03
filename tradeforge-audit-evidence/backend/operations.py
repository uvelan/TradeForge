import csv
import json
import re
from pathlib import Path

root = Path(__file__).parent
probe = json.loads((root / "probe.json").read_text(encoding="utf-8-sig"))

areas = (
    ("BE-01", r"^/(?:research/)?api/health$"),
    ("BE-03", r"^/api/(?:mt5$|datasets/mt5$)"),
    ("BE-02", r"^/api/datasets"),
    ("BE-05", r"/api/market/(?:quote|mt5/[^/]+)$"),
    ("BE-07", r"/api/market/(?:status|candles)$"),
    ("BE-08", r"/api/(?:datasets|forex/(?:chart|coverage|candles))"),
    ("BE-09", r"/api/(?:forex/(?:retry|bi5)|market/import/(?:reviewed|bi5))$"),
    ("BE-10", r"/api/market/(?:imported-deals|import/mt5(?:-deals)?)$"),
    ("BE-11", r"/api/market/arrival"),
    ("BE-13", r"/api/indicators/(?:smt|signals)"),
    ("BE-12", r"/api/indicators(?:$|/evaluate$|/calculate$)"),
    ("BE-14", r"/api/(?:overview|risk|analytics|trades)"),
    ("BE-17", r"/api/(?:journal/entries|drawings|workspace|chart-snapshots)"),
    ("BE-15", r"/api/journal"),
    ("BE-23", r"/api/(?:month-replay|ai/packages/\{package_id\}/recorded)"),
    ("BE-16", r"/api/ai"),
    ("BE-18", r"/api/learning"),
    ("BE-20", r"/api/backtest/runs/\{run_id\}/trades/"),
    ("BE-19", r"/api/backtest"),
    ("BE-22", r"/api/replay/sessions/\{session_id\}/(?:higher-timeframe|structure-liquidity|crt|confluence|zones)"),
    ("BE-21", r"/api/replay"),
    ("BE-24", r"/api/paper"),
    ("BE-25", r"/api/statements"),
    ("BE-26", r"/api/strategies"),
    ("BE-27", r"/api/strategy-evaluations"),
    ("BE-30", r"/api/historical-strategy-runs/.+/(?:recorded-replay|recorded-sessions)$"),
    ("BE-28", r"/api/historical-strategy-runs"),
)


def pattern(route):
    return re.compile(re.sub(r"\\\{[^{}]*\\\}", r"[^/]+", re.escape(route)) + "$")


with (root / "operations.csv").open("w", encoding="utf-8", newline="") as output:
    writer = csv.writer(output)
    writer.writerow(["Operation ID", "Capability ID", "Owner", "Method", "Entry path", "Intended handler",
                     "Probe coverage", "Observed contract status", "Evidence or gap"])
    for ordinal, item in enumerate(probe["routes"], 1):
        capability = next((area for area, expression in areas if re.search(expression, item["path"])), None)
        assert capability, item
        route_re = pattern(item["path"])
        exact_paths = {r["path"] for r in probe["routes"] if r["method"] == item["method"]}
        executed = [check for check in probe["checks"]
                    if check["method"] == item["method"] and route_re.fullmatch(check["route"])
                    and (check["route"] == item["path"] or check["route"] not in exact_paths)]
        status = ", ".join(str(check["actual"]) for check in executed)
        labels = "; ".join(check["label"] for check in executed)
        writer.writerow([f"BE-API-{ordinal:03}", capability, "backend", item["method"], item["path"],
                         item["summary"], "runtime exercised" if executed else "source only",
                         status or "indeterminate",
                         labels or "Registered in OpenAPI. Consult capability row for fixture or provider evidence."])

