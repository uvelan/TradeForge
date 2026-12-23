"""Track the first eight unanimous FX vetoes as independent hypothetical entries."""
import argparse
from contextlib import closing
import csv
from datetime import date, datetime, timezone
import json
import math
import sqlite3
import time

import numpy as np

from scripts import ai_live_paper as live
from scripts.ai_comparison import ARMS, BASE, current_reviews
from scripts.ai_history import LOCAL, save


VETOES = {
    "ml": {"NO_PATTERN", "NO_MATCHING_FVG", "NO_VOLATILITY", "SESSION_LIMIT",
           "COST_LIMIT", "RISK_FILTER", "BELOW_CUTOFF"},
    "gemma": {"WEAK_IMPULSE", "CONFLICT", "UNCERTAIN"},
    "bonsai": {"WEAK_IMPULSE", "CONFLICT", "COST", "INVALIDATION", "UNCERTAIN"},
}


def genuine_veto(review, name):
    vote = review.get(name)
    if not isinstance(vote, dict) or vote.get("verdict") != "SKIP" or "error" in vote:
        return False
    reason, finished = vote.get("reason"), vote.get("finished_ms")
    close = review["facts"]["close_ms"]
    if (reason not in VETOES[name] or type(finished) is not int
            or not close <= review["at"] <= finished < close + 60000):
        return False
    if name != "ml":
        return True
    if reason == "RISK_FILTER" and vote.get("missing_features") != 0:
        return False
    cutoff = vote.get("cutoff")
    if type(cutoff) not in (int, float) or not math.isfinite(cutoff):
        return False
    if reason == "BELOW_CUTOFF":
        score = vote.get("score")
        return type(score) in (int, float) and math.isfinite(score) and score < cutoff
    return True


def cohort(book):
    if (book["order_authority"] is not False or book["diagnostic_only"] is not True
            or set(book["books"]) != set(ARMS)):
        raise ValueError("Expected six isolated paper books")
    cfg = book["config"]
    if cfg["latency_ms"] != 250 or not cfg["lanes"] or any(
            (l["quantity"], l["slip_ticks"], l["fee_cents_per_lot"], l["stop_ticks"], l["target_ticks"])
            != (1000, 1, 350, 100, 300) for l in cfg["lanes"]):
        raise ValueError("Unexpected replay assumptions")
    rows = []
    ordered = sorted(current_reviews(book).items(), key=lambda item: (item[1]["at"], item[0]))
    for ref, r in ordered:
        if all(genuine_veto(r, name) for name in ARMS["D"]):
            f = r["facts"]
            if f["symbol"] not in LOCAL or f["side"] not in ("BUY", "SELL"):
                raise ValueError("Unknown FX setup")
            rows.append(dict(setup_id=ref, symbol=f["symbol"], side=f["side"], signal_ms=r["at"]))
            if len(rows) == 8:
                return rows
    raise ValueError("Missing original rejected setups")


def advance(row, ticks):
    """Consume ordered ticks, including later ticks tied at the entry millisecond."""
    if row.get("outcome") in ("TP", "SL"):
        return row
    ms, bid, ask = ticks
    side = 1 if row["side"] == "BUY" else -1
    if "entry" not in row:
        i = int(ms.searchsorted(row["signal_ms"] + 250))
        if i == len(ms) or ms[i] >= row["signal_ms"] + 30000:
            raise ValueError("Original executable quote unavailable")
        entry = int(ask[i]+1 if side == 1 else bid[i]-1)
        row = dict(row, entry=entry, entry_ms=int(ms[i]), sl=entry-side*100, tp=entry+side*300)
        start = i+1
    else:
        # Require overlap with the previous mark. A reconnect must backfill every
        # intervening tick, even when price has already returned inside the range.
        i = int(ms.searchsorted(row["mark_ms"])) + row["ordinal"]
        if (i >= len(ms) or ms[i] != row["mark_ms"]
                or (bid if side == 1 else ask)[i] != row["mark"]):
            raise ValueError("MT5 history does not overlap the saved mark")
        start = i+1
    prices = bid if side == 1 else ask
    moves = side*(prices[start:]-row["entry"])
    hits = np.flatnonzero((moves <= -100) | (moves >= 300))
    j = start+int(hits[0]) if len(hits) else len(ms)-1
    mark = int(prices[j])
    outcome = "OPEN"
    if len(hits):
        outcome = "TP" if side*(mark-row["entry"]) >= 300 else "SL"
    # For these USD-quoted pairs, 1,000 units earn one cent per point.
    # Entry includes one point of slippage. Charge four cents per side and
    # another point of slippage on exit, including gap-through exits.
    marked = side*(mark-row["entry"])-4
    return dict(row, mark=mark, mark_ms=int(ms[j]), ordinal=j-int(ms.searchsorted(ms[j])),
                outcome=outcome, net_cents=marked-5 if len(hits) else marked,
                exit=mark-side if len(hits) else None)


def paper_rows(book, quotes, now):
    rows = []
    for arm in ARMS:
        state = book["books"][arm]["state"]
        closed = sum(e["native_net"] for e in state["episodes"])
        floating = 0
        for pos in state["positions"].values():
            side = pos["side"]
            at, bid, ask = quotes[pos["item"]["symbol"]]
            if pos["unpriced"] or not 0 <= now-at <= 10000 or at < pos["opened_ms"]:
                floating = None
                break
            mark = bid if side > 0 else ask
            floating += pos["net"]+sum(side*(mark-price)*qty//1000 for price,qty in pos["lots"])
        rows.append(dict(arm=arm, open=len(state["positions"]), closed=len(state["episodes"]),
                         realized_cents=closed, floating_cents=floating,
                         net_cents=None if floating is None else closed+floating))
    return rows


def snapshot(mt, book, rows, now):
    quotes, data = {}, {}
    symbols = {p["item"]["symbol"] for b in book["books"].values()
               for p in b["state"]["positions"].values()}
    for symbol in LOCAL:
        cursors = [r.get("mark_ms",r["signal_ms"]) for r in rows if r["symbol"] == symbol
                   and r.get("outcome","OPEN") == "OPEN"]
        if not cursors and symbol not in symbols:
            continue
        start = min([now-30000, *cursors])
        ms, bid, ask = data[symbol] = live.ticks(mt,symbol,start,now)
        quotes[symbol] = (int(ms[-1]),int(bid[-1]),int(ask[-1])) if len(ms) else (0,0,0)
    rows = [advance(r,data[r["symbol"]]) if r.get("outcome","OPEN") == "OPEN" else r for r in rows]
    opened = [r for r in rows if r["outcome"] == "OPEN"]
    net = sum(r["net_cents"] for r in rows)
    status = "MONITORING" if opened else "COMPLETE"
    if any(now-r["mark_ms"] > 10000 for r in opened):
        status = "WAITING_FOR_QUOTES"
    paper_status = book["status"]
    if paper_status != "STOPPED" and now-book["updated_ms"] > 30000:
        paper_status = "STALE"
    return dict(diagnostic_only=True, order_authority=False, status=status, updated_ms=now,
                started_ms=book["started_ms"], paper_ms=book["updated_ms"], paper_status=paper_status,
                rows=rows, tp=sum(r["outcome"]=="TP" for r in rows), sl=sum(r["outcome"]=="SL" for r in rows),
                open=len(opened), net_cents=net, liquidation_cents=net-5*len(opened),
                realized_cents=net-sum(r["net_cents"] for r in opened), paper=paper_rows(book,quotes,now))


def history(path, panel):
    def dollars(value):
        return "" if value is None else f"{value/100:.2f}"
    values = dict(utc=datetime.fromtimestamp(panel["updated_ms"]/1000,timezone.utc).isoformat(),
                  status=panel["status"], tp=panel["tp"], sl=panel["sl"], open=panel["open"],
                  rejected_usd=dollars(panel["net_cents"]), realized_usd=dollars(panel["realized_cents"]),
                  close_now_usd=dollars(panel["liquidation_cents"]), paper_status=panel["paper_status"])
    for i,r in enumerate(panel["rows"],1):
        values[f"setup_{i}_usd"] = dollars(r["net_cents"])
        values[f"setup_{i}_result"] = r["outcome"]
    for r in panel["paper"]:
        values[r["arm"]+"_usd"] = dollars(r["net_cents"])
    with path.open("a", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f,fieldnames=list(values))
        if not f.tell():
            writer.writeheader()
        writer.writerow(values)


class CohortChanged(ValueError):
    pass


def verify_cohort(book, started, selected):
    try:
        if book["started_ms"] == started and cohort(book) == selected:
            return
    except (TypeError, ValueError, KeyError):
        pass
    raise CohortChanged("Rejected setup cohort changed")


def watch(mt, folder):
    source = folder/"book.json"
    saved = folder/"rejected.json"
    book = json.loads(source.read_bytes())
    selected = cohort(book)
    started = book["started_ms"]
    rows = selected
    if saved.exists():
        previous = json.loads(saved.read_bytes())
        rows = previous["rows"]
        verify_cohort(book, previous["started_ms"], [
            {k:r.get(k) for k in ("setup_id","symbol","side","signal_ms")} for r in rows])
        if previous["status"] == "COMPLETE":
            return
    last = None
    connected = False
    while True:
        try:
            if not connected:
                if not mt.initialize(timeout=8000):
                    raise RuntimeError("MT5 unavailable")
                connected = True
            live.check_terminal(mt)
            book = json.loads(source.read_bytes())
            verify_cohort(book, started, selected)
            panel = snapshot(mt,book,rows,live.clock())
            fingerprint = (panel["updated_ms"]//60000, panel["tp"], panel["sl"],
                           tuple((p["open"],p["closed"]) for p in panel["paper"]))
            if last != fingerprint:
                history(folder/"rejected.csv",panel)
                last = fingerprint
                print(panel["updated_ms"],panel["status"],panel["open"],panel["net_cents"],flush=True)
            save(saved,panel)
            save(BASE/"rejected-panel.json",panel)
            rows = panel["rows"]
            if panel["status"] == "COMPLETE":
                return
            time.sleep(5)
        except CohortChanged:
            raise
        except Exception as error:
            print(live.clock(),type(error).__name__,str(error)[:140],flush=True)
            mt.shutdown()
            connected = False
            time.sleep(10)


def main():
    import MetaTrader5 as mt
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day",type=date.fromisoformat,required=True)
    args = parser.parse_args()
    with closing(sqlite3.connect(BASE/"rejected.sqlite3",timeout=0)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        try:
            watch(mt,BASE/args.day.isoformat())
        finally:
            mt.shutdown()


if __name__ == "__main__":
    main()
