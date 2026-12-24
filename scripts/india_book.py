"""One-share, long-only shadow ledger. All cash amounts are integer paise."""
from datetime import datetime

from research_backend.app.agent_charges import india
from research_backend.app.markets.contracts import IST
from scripts.india_signals import MINUTE, LISTINGS, opening


def empty(candidate, day):
    return dict(venue=candidate.venue, day=str(day), model=candidate.info, trades=[], decisions={},
                updated_ms=0, signals=0, scored=0, last_scan=None, blocked=0)


def net(venue, buy, sell):
    fees = sum(india(venue, buy, sell).values())
    return sell - buy - fees, fees


def enter(symbol, decision, stamp, price):
    return dict(symbol=symbol, signal_ms=decision["at"], score=decision["score"],
                opened_ms=stamp, buy=price, due_ms=decision["due"], closed_ms=None,
                sell=None, fees=None, realized=None)


def close(venue, trade, stamp, price):
    amount, fees = net(venue, trade["buy"], price)
    trade.update(closed_ms=stamp, sell=price, realized=amount, fees=fees)


def pending_signals(book):
    return [d for d in book["decisions"].values() if d["state"] == "PENDING"]


def scan(book, model, day, minute, inputs, now):
    """A completed bar can produce one decision per symbol in the following minute."""
    indices, blocks = inputs
    start = opening(day)
    completed = start + (minute + 1) * MINUTE
    if (minute not in range(30, 345, 5) or not completed <= now < completed + 45000
            or book["day"] != str(day) or book["venue"] != model.venue or book["model"] != model.info
            or str(day) <= model.through):
        return
    held = {t["symbol"] for t in book["trades"] if t["closed_ms"] is None}
    for symbol in LISTINGS:
        key = f"{minute}:{symbol}"
        bars = blocks.get((model.venue, symbol))
        if key in book["decisions"] or bars is None:
            continue
        score = model.score(symbol, bars, indices, minute).get(minute)
        if score is None:
            continue
        take = score >= model.threshold
        book["scored"] += 1
        book["signals"] += int(take)
        state = "PENDING" if take else "PASS"
        if take and symbol in held:
            state = "BLOCKED"
            book["blocked"] += 1
        book["decisions"][key] = dict(symbol=symbol, at=now, score=score, expiry=completed + MINUTE,
                                      due=completed + 15 * MINUTE, state=state)
    book["last_scan"] = completed


def fresh(q, now):
    return bool(q and 0 <= now-q["observed"] <= 10000 and 0 <= now-q["trade_ms"] <= 10000
                and 0 < q["bid"] <= q["ask"] and q["trade_ms"] <= q["observed"])


def advance(book, quotes, now, *, market_open):
    day = datetime.fromtimestamp(now/1000, IST).date()
    start = opening(day)
    active = (market_open and str(day) == book["day"] and now >= book["updated_ms"]
              and start <= now < start+375*MINUTE)
    good = {s:q for s,q in quotes.items() if active and q["venue"] == book["venue"]
            and q["symbol"] == s and s in LISTINGS and fresh(q, now)}
    held = set()
    for t in book["trades"]:
        if t["closed_ms"] is not None:
            continue
        symbol = t["symbol"]
        q = good.get(symbol)
        if q and min(q["trade_ms"], q["observed"]) >= t["due_ms"]:
            close(book["venue"], t, q["observed"], q["bid"])
        else:
            held.add(symbol)
    for d in pending_signals(book):
        s = d["symbol"]
        q = good.get(s)
        if now >= d["expiry"] or not active or s in held:
            d["state"] = "BLOCKED"
            book["blocked"] += 1
        elif q and min(q["observed"], q["trade_ms"]) > d["at"]:
            book["trades"].append(enter(s, d, q["observed"], q["ask"]))
            d["state"] = "FILLED"
            held.add(s)
    return good


def project(book, quotes, now):
    floating = realized = 0
    priced = True
    rows = []
    for t in book["trades"]:
        q = quotes.get(t["symbol"])
        row = dict(t, mark=None, mark_ms=None, mark_until_ms=None, floating=None)
        if t["closed_ms"] is not None:
            realized += t["realized"]
        elif (fresh(q, now) and q["venue"] == book["venue"] and q["symbol"] == t["symbol"]
              and q["observed"] >= t["opened_ms"]):
            value, fees = net(book["venue"], t["buy"], q["bid"])
            row.update(mark=q["bid"], mark_ms=q["observed"], mark_until_ms=q["trade_ms"]+10000,
                       floating=value, fees=fees)
            floating += value
        else:
            priced = False
        rows.append(row)
    return dict(venue=book["venue"], day=book["day"], model=book["model"], trades=rows, scored=book["scored"],
                signals=book["signals"], last_scan=book["last_scan"], blocked=book["blocked"],
                pending=len(pending_signals(book)), realized=realized, floating=floating if priced else None)


def replay(candidate, day, inputs):
    """Separate session audit using the historical study's next-open convention."""
    indices, blocks = inputs
    if str(day) <= candidate.through:
        raise ValueError("Use a session after the audit cutoff")
    book = empty(candidate, day)
    for symbol in LISTINGS:
        bars = blocks.get((candidate.venue, symbol))
        if bars is None:
            continue
        next_minute = 0
        for i, score in candidate.score(symbol, bars, indices, 359).items():
            book["scored"] += 1
            if score < candidate.threshold:
                continue
            book["signals"] += 1
            if i < next_minute:
                book["blocked"] += 1
                continue
            next_minute = i + 15
            if bars[i+1, 5] <= 0 or bars[i+15, 5] <= 0:
                book["blocked"] += 1
                continue
            at = opening(day)+(i+1)*MINUTE
            d = dict(at=at, score=score, due=at+15*MINUTE)
            t = enter(symbol, d, at, int(bars[i+1, 1]))
            close(candidate.venue, t, d["due"], int(bars[i+15, 4]))
            book["trades"].append(t)
    if not book["scored"]:
        raise ValueError("No verifiable completed bars")
    book["trades"].sort(key=lambda x:x["opened_ms"])
    return project(book, {}, 0)
