"""Net results, chronological validation, deterministic block resampling and local trade review."""

from collections import Counter, defaultdict
from math import ceil
from random import Random
from statistics import mean, median

MODEL = "FX_NEIGHBORS_V1"


def ratio(n, d):
    return round(n / d, 5) if d else None


def stats(trades):
    values = [t["net"] for t in trades]
    wins = sum(x > 0 for x in values)
    losses = sum(x < 0 for x in values)
    gross = sum(t["gross"] for t in trades)
    return {
        "trades": len(values),
        "wins": wins,
        "losses": losses,
        "net": sum(values),
        "gross": gross,
        "fees": gross - sum(values),
        "win_rate": ratio(wins, len(values)),
        "expectancy": ratio(sum(values), len(values)),
        "profit_factor": ratio(sum(x for x in values if x > 0), -sum(x for x in values if x < 0)),
        "average_r": round(mean(t["net"] / t["risk"] for t in trades), 5) if trades else None,
    }


def segments(trades):
    groups = defaultdict(list)
    for t in trades:
        for field in ("symbol", "side", "session", "strategy", "reason"):
            groups[(field, t[field])].append(t)
    return [
        {"field": field, "label": value, **stats(rows)} for (field, value), rows in sorted(groups.items())
    ]


def sequence(windows):
    total = peak = draw = 0
    curve = [0]
    trades = []
    for w in windows:
        total += w["net"]
        peak = max(peak, total)
        draw = max(draw, peak - total)
        curve.append(total)
        trades.extend(w["trades"])
    return {
        **stats(trades),
        "curve": curve,
        "window_drawdown": draw,
        "worst_intraday": max((w["drawdown"] for w in windows), default=0),
        "halts": sum(bool(w["halt"]) for w in windows),
        "rejected": sum(w["rejected"] for w in windows),
        "windows": len(windows),
    }


def bootstrap(windows, seed, iterations):
    # Sample whole windows, keeping correlated trades and zero-trade days together.
    values = [w["net"] for w in windows]
    if len(values) < 3 or not any(w["trades"] for w in windows):
        return {"available": False, "reason": "Requires at least three windows and one closed trade"}
    random = Random(seed)
    totals, draws = [], []
    for _ in range(iterations):
        pnl = peak = draw = 0
        for _ in values:
            pnl += random.choice(values)
            peak = max(peak, pnl)
            draw = max(draw, peak - pnl)
        totals.append(pnl)
        draws.append(draw)
    totals.sort()
    draws.sort()

    def percentile(rows, p):
        return rows[ceil(len(rows) * p) - 1]

    return {
        "available": True,
        "seed": seed,
        "iterations": iterations,
        "net_p05": percentile(totals, 0.05),
        "net_median": median(totals),
        "net_p95": percentile(totals, 0.95),
        "drawdown_p95": percentile(draws, 0.95),
        "loss_fraction": ratio(sum(x < 0 for x in totals), iterations),
    }


def neighbors(trades, current):
    """K-nearest neighbors over entry features only. Labels must already have settled."""

    def distance(t):
        hour = abs(t["opened"] % 86400000 - current["opened"] % 86400000)
        return (
            min(hour, 86400000 - hour) / 3600000
            + abs(t["spread"] - current["spread"]) / 10
            + abs(t["stop_points"] - current["stop_points"]) / 100
            + abs(t["target_points"] - current["target_points"]) / 200
        )

    previous = [
        t
        for t in trades
        if t["closed"] < current["opened"]
        and (t["symbol"], t["side"], t["strategy"])
        == (current["symbol"], current["side"], current["strategy"])
    ]
    nearest = sorted(previous, key=lambda t: (distance(t), t["id"]))[:7]
    return {
        "model": MODEL,
        "eligible": len(previous),
        "ids": [t["id"] for t in nearest],
        "outcome": stats(nearest) if len(nearest) >= 3 else None,
    }


def ranking(candidates, results, count, minimum):
    """Use only windows strictly preceding the next test. Deterministic ties."""
    board = []
    for c in candidates:
        rows = [results[(i, c["key"])] for i in range(count)]
        s = sequence(rows)
        score = s["net"] - max(s["window_drawdown"], s["worst_intraday"])
        board.append(dict(key=c["key"], score=score, eligible=s["trades"] >= minimum, **s))
    return sorted(board, key=lambda e: (not e["eligible"], -e["score"], e["key"]))


def select(spec, results, index):
    board = ranking(spec["candidates"], results, index, spec["minimum"])
    return board[0]["key"] if board[0]["eligible"] else None


def report(spec, results):
    candidates = spec["candidates"]
    n = len(spec["windows"])
    train = spec["train"]
    count = n - 1 if train else n
    board = ranking(candidates, results, count, spec["minimum"])
    folds = []
    if train:
        for index in range(train, n):
            key = select(spec, results, index)
            outcome = (
                results[(index, key)]
                if key
                else {"net": 0, "trades": [], "halt": None, "rejected": 0, "drawdown": 0}
            )
            folds.append(
                {
                    "index": index,
                    "key": key,
                    "trained_on": index,
                    "net": outcome["net"],
                    "count": len(outcome["trades"]),
                    "reason": None if key else "NO_ELIGIBLE_CANDIDATE",
                }
            )
        windows = [
            results[(f["index"], f["key"])]
            if f["key"]
            else {"net": 0, "trades": [], "halt": None, "rejected": 0, "drawdown": 0}
            for f in folds
        ]
    else:
        windows = [results[(i, board[0]["key"])] for i in range(n)]
    trades = sorted((t for w in windows for t in w["trades"]), key=lambda t: (t["opened"], t["id"]))
    checks = [{"trade": t["id"], **neighbors(trades, t)} for t in trades]
    metrics = sequence(windows)
    warnings = []
    if not train:
        warnings.append("In-sample comparison. No independent validation.")
    if metrics["trades"] < 30:
        warnings.append("Fewer than 30 closed trades. Estimates are exploratory.")
    if not board[0]["eligible"]:
        warnings.append("No candidate met the minimum trade count.")
    if train and metrics["net"] < 0 and board[0]["net"] > 0:
        warnings.append("Positive development P&L reversed out of sample.")
    if metrics["halts"]:
        warnings.append("At least one session hit a risk halt.")
    losses = Counter(t["reason"] for t in trades if t["net"] < 0)
    costs = metrics["fees"]
    return {
        "scope": "WALK_FORWARD" if train else "IN_SAMPLE",
        "metrics": metrics,
        "leaderboard": board,
        "folds": folds,
        "selected": None if train else board[0]["key"],
        "warnings": warnings,
        "bootstrap": bootstrap(windows, spec["seed"], spec["iterations"]),
        "segments": segments(trades),
        "trades": trades,
        "neighbors": checks,
        "loss_reasons": dict(losses),
        "review": {
            "fees": costs,
            "gross": metrics["gross"],
            "fee_reversal": metrics["gross"] > 0 >= metrics["net"],
            "average_adverse_points": ratio(sum(t["mae"] for t in trades), len(trades)),
            "average_favorable_points": ratio(sum(t["mfe"] for t in trades), len(trades)),
        },
        "trials": [
            {"index": i, "key": k, "net": v["net"], "trades": len(v["trades"]), "proof": v["trial_hash"]}
            for (i, k), v in sorted(results.items())
        ],
    }
