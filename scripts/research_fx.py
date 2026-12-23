"""Cross-check the archived five-year FX simulations. No feeds or strategies are pooled."""

import csv
import hashlib
import json
from collections import defaultdict
from math import isclose
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "docs/research/hw-strategies/ny-reversal-results"


def reconcile(root=ROOT):
    with (root / "fills.csv").open(encoding="utf-8-sig", newline="") as source:
        fills = list(csv.DictReader(source))
    with (root / "summary.csv").open(encoding="utf-8-sig", newline="") as source:
        summary = list(csv.DictReader(source))
    books = defaultdict(list)
    seen = set()
    for item in fills:
        feed, model, pair = (item[k] for k in ("feed", "model", "pair"))
        key = feed, model, pair, item["fill_ms"], item["direction"]
        if key in seen or item["direction"] not in ("long", "short"):
            raise ValueError("Duplicate or invalid historical entry")
        seen.add(key)
        if item["status"] == "unresolved_fill":
            if item["r"] or item["exit_ms"]:
                raise ValueError("Unexpected price on unresolved fill")
        else:
            sign = 1 if item["direction"] == "long" else -1
            points = (int(item["exit_price"]) - int(item["entry"])) * sign - int(item["cost_points"])
            if (
                int(item["exit_ms"]) < int(item["fill_ms"])
                or int(item["risk_points"]) <= 0
                or points != int(item["points"])
                or not isclose(points / int(item["risk_points"]), float(item["r"]))
            ):
                raise ValueError("FX outcome arithmetic changed")
        for name in (pair, "All"):
            books[feed, model, name].append(item)
    reports = []
    for ref in summary:
        group = ref["feed"], ref["strategy"], ref["pair"]
        observations = books.pop(group)
        closed = sorted([r for r in observations if r["r"]], key=lambda r: int(r["exit_ms"]))
        net = sum(float(r["r"]) for r in closed)
        unknown = len(observations) - len(closed)
        if (
            unknown != int(ref["unresolved"])
            or len(closed) != int(ref["closed"])
            or not isclose(net, float(ref["net_r"]), abs_tol=1e-9)
        ):
            raise ValueError("FX summary mismatch for " + str(group))
        # An additional cost equal to each row's archived cost, with no imputed fills.
        stress = sum(float(r["r"]) - int(r["cost_points"]) / int(r["risk_points"]) for r in closed)
        if group[2] == "All":
            reports.append(
                {
                    "feed": group[0],
                    "model": group[1],
                    "closed": len(closed),
                    "unresolved": unknown,
                    "net_r": round(net, 5),
                    "double_cost_r": round(stress, 5),
                    "without_best_r": round(net - max(float(r["r"]) for r in closed), 5),
                    "last_year_r": round(
                        sum(float(r["r"]) for r in closed if r["session"] >= "2025-12-18"), 5
                    ),
                }
            )
    if books or not reports:
        raise ValueError("Incomplete FX summary")
    return {
        "records": len(fills),
        "checked_groups": len(summary),
        "models": reports,
        "ledger_sha256": hashlib.sha256(
            (root / "fills.csv").read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest(),
        "source": "Historical simulations from saved quote studies. No tick regeneration.",
        "promotion": "BLOCKED",
        "order_authority": False,
    }


if __name__ == "__main__":
    print(json.dumps(reconcile(), allow_nan=False))
