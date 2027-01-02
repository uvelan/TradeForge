"""Cross-sectional India entry study. No model override or order authority."""

from collections import defaultdict
from statistics import median

from scripts.india_cost_study import Book
from scripts.india_entry_study import study
from scripts.india_signal_quality import FEATURES, signals


def picks(snapshot):
    """Select from simultaneously available, continuously priced names only."""
    if len(snapshot) < 6:
        return {}
    entries = defaultdict(dict)
    for name, x in snapshot.items():
        others = [v for s, v in snapshot.items() if s != name]
        broad = median(v["move5"] for v in others)
        bounce = median(v["move1"] for v in others)
        deficit = broad - x["move5"]
        lead = x["move30"] - median(v["move30"] for v in others)
        cost = x["fee_drag"]
        # Do not chase a new low or a stock already back near its average.
        if x["move1"] <= 0 or x["body"] <= 0 or x["relative_volume"] < 1:
            continue
        if bounce >= 0 and deficit >= 2 * cost and x["move5"] <= -2 * cost and x["vwap_distance"] <= -cost:
            entries["recovery"][name] = deficit / cost
        if lead >= 2 * cost and x["move30"] > 0 and x["move5"] < 0 and x["vwap_distance"] > 0 and x["vwap_change"] > 0:
            entries["leader"][name] = lead / cost
    return {arm: min(ranks, key=lambda name: (-ranks[name], name)) for arm, ranks in entries.items()}


def select(venue, current, *, support=None):
    by_minute = defaultdict(dict)
    for name, bars in current.items():
        for m, features, _ in signals(venue, bars):
            by_minute[m][name] = dict(zip(FEATURES, features, strict=True))
    if support is not None:
        support.extend(m for m, values in by_minute.items() if len(values) >= 6)
    selected = {}
    for m in sorted(by_minute):
        for arm, name in picks(by_minute[m]).items():
            selected.setdefault(arm, (m, name))
    return selected


def annotate(book, tape):
    """Retain the actual book's timing. Gross is in paise before adverse prices and fees."""
    for trade in book["trades"]:
        b = tape[trade["day"], trade["symbol"]]
        entry, exit_index = trade["minute"] + 1, trade["exit"]
        if exit_index < entry + 15 or b[entry, 5] <= 0 or b[exit_index, 5] <= 0:
            raise ValueError("Invalid execution time")
        raw_buy, raw_sell = int(b[entry, 4]), int(b[exit_index, 1])
        gross = raw_sell - raw_buy
        slip = gross - (trade["sell"] - trade["buy"])
        if slip < 0 or gross - slip - trade["fees"] != trade["net"]:
            raise ValueError("Unreconciled prices")
        trade.update(raw_buy=raw_buy, raw_sell=raw_sell, gross=gross, slip=slip)
    if pending := book["unresolved"]:
        pending["raw_buy"] = int(tape[pending["day"], pending["symbol"]][pending["minute"] + 1, 4])
    book["after_slip"] = book["gross"]
    book["gross"] = sum(t["gross"] for t in book["trades"])
    book["slip"] = sum(t["slip"] for t in book["trades"])
    if book["gross"] - book["slip"] - book["fees"] != book["net"]:
        raise ValueError("Unreconciled book")


def compare(venue, calendar, tape, start, *, symbols):
    """Use prior studies directly for validation, baselines and expected coverage."""
    arms = ("recovery", "leader")
    slips = (2, 5)
    names = tuple(symbols)
    result = study(venue, calendar, tape, start, symbols=names, slips=slips)
    books = {(arm, s): Book(venue, "timer", s) for arm in arms for s in slips}
    counts = dict.fromkeys(arms, 0)
    peer_slots = {}
    for day in calendar:
        if day < start:
            continue
        current = {n: tape[day, n] for n in names if (day, n) in tape and tape[day, n] is not None}
        support = []
        selected = select(venue, current, support=support)
        peer_slots[day] = len(support)
        for arm, (minute, symbol) in selected.items():
            counts[arm] += 1
            for s in slips:
                books[arm, s].session(day, [(minute, symbol, current[symbol], True)])
    result.update(peer_slots=peer_slots, peer_coverage=any(peer_slots.values()))
    result["signals"].update(counts)
    for s in slips:
        reports = result["books"][str(s)]
        for arm in arms:
            reports[arm] = books[arm, s].report(counts[arm])
        for report in reports.values():
            annotate(report, tape)
    return result
