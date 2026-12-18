"""Read-only source index. Review labels are never passed to a signal detector."""
import csv
from pathlib import Path

INDEX = Path(__file__).resolve().parents[2] / "docs/research/hw-strategies/chart-index.csv"
TOPICS = {
    "W09": "Turtle Soup / smart money reversal · swing and reclaim rules incomplete",
    "W10": "Mitigation block · failed MSS and candle bounds unresolved",
    "W17": "CRT with SMT · 1-5-9 clock and timezone unresolved",
    "W18": "Market phases · consolidation, expansion, retracement and reversal",
    "W19": "External and internal liquidity · ERL, IRL, LRB, LRS, ACC1, RET and ACC2",
    "W20": "Forever · SMT and FVG example without a separate rule set",
    "W22": "Balanced price range (BPR), OHLC 16 class and TFO · headings only",
}


def readiness(symbol):
    if symbol in ("GBPUSD", "AUDUSD"):
        return "Replay supported · verify feed, 0.00001 points, NY sessions and date coverage on each run"
    if symbol in ("EURUSD", "NZDUSD"):
        return "Peer only · no verified execution ticks in the CRT archive"
    if symbol == "MNQ":
        return "Review only · contract, tick value and rollover schedule required"
    if symbol == "BTCUSDT":
        return "Review only · no verified 24-hour historical archive or named peer"
    return "Review only · feed, price increment, session and coverage unverified"


def examples():
    with INDEX.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    items = []
    for row in rows:
        source = row["source"].removesuffix(".pdf")
        label = f"{source} pp. {row['first_page']}–{row['last_page']}"
        items.append(dict(row, label=label, readiness=readiness(row["instrument"]),
                          duplicate=source=="HW-8"))
    for key, title in TOPICS.items():
        items.append(dict(label=f"MyTreade {key}", related_word_rules=key, family=title,
                          readiness="Review only · incomplete rules", duplicate=False))
    return items
