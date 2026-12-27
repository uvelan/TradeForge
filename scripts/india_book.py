"""One-share, long-only shadow ledger. All cash amounts are integer paise."""
from datetime import date, datetime
import math

from research_backend.app.agent_charges import india
from research_backend.app.markets.contracts import IST, digest
from scripts.india_signals import MINUTE, LISTINGS, opening


def empty(candidate, day):
    return dict(schema=2, venue=candidate.venue, day=str(day), model=candidate.info, trades=[], carry=[], decisions={},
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


def reserved(book):
    """One share, fully cash backed until both closure and price are known."""
    return sum(t["buy"] for t in book["trades"] + book.get("carry", [])
               if t["closed_ms"] is None or t["realized"] is None)


def _day(stamp):
    return datetime.fromtimestamp(stamp/1000, IST).date()


def _positive(value):
    return type(value) is int and value > 0


def _check_receipt(book, t, receipt, now):
    # The caller supplies the independently verified digest. A quote, deadline or
    # market status is never a receipt for a completed paper exit.
    day = _day(t["opened_ms"])
    if (not isinstance(receipt, dict) or set(receipt) != {
            "kind", "source_id", "venue", "day", "model_sha256", "symbol", "opened_ms", "closed_ms", "sell"}
            or receipt["kind"] != "PAPER_EXIT" or not isinstance(receipt["source_id"], str)
            or not receipt["source_id"].strip() or receipt["venue"] != book["venue"]
            or receipt["day"] != str(day) or receipt["model_sha256"] != book["model"]["sha256"]
            or receipt["symbol"] != t["symbol"] or not _positive(receipt["opened_ms"])
            or receipt["opened_ms"] != t["opened_ms"] or not _positive(receipt["closed_ms"])
            or not t["due_ms"] <= receipt["closed_ms"] < opening(day)+375*MINUTE
            or receipt["closed_ms"] > now or receipt["closed_ms"] != t["closed_ms"]
            or (receipt["sell"] is not None and not _positive(receipt["sell"]))):
        raise ValueError("Invalid paper exit evidence")


def resolve(book, receipt, verified_sha256, now):
    """Apply a previously verified paper exit or its price correction exactly once."""
    if (not isinstance(receipt, dict) or digest(receipt) != verified_sha256
            or not _positive(now) or now < book["updated_ms"]):
        raise ValueError("Unverified receipt or reversed clock")
    matches = [t for t in book["trades"] + book["carry"] if t["symbol"] == receipt.get("symbol")
               and t["opened_ms"] == receipt.get("opened_ms")]
    if len(matches) != 1:
        raise ValueError("Unknown or ambiguous position")
    t = matches[0]
    closed = receipt.get("closed_ms")
    _check_receipt(book, dict(t, closed_ms=closed), receipt, now)
    history = t.get("evidence", [])
    if any(e["sha256"] == verified_sha256 for e in history):
        return False
    if t["closed_ms"] is not None and (t["closed_ms"] != closed or t["realized"] is not None
                                        or receipt["sell"] is None):
        raise ValueError("Conflicting paper exit")
    if receipt["sell"] is None:
        t["closed_ms"] = closed
    else:
        close(book["venue"], t, closed, receipt["sell"])
    t["evidence"] = [*history, dict(receipt=receipt.copy(), sha256=verified_sha256, recorded_ms=now)]
    book["updated_ms"] = now
    return True


def validate(book):
    """Accept the original open/settled format only when its meaning is unambiguous."""
    legacy = "schema" not in book
    if (legacy and "carry" in book) or (not legacy and (book["schema"] != 2 or not isinstance(book.get("carry"), list))):
        raise ValueError("Invalid ledger schema")
    current = date.fromisoformat(book["day"])
    fills = set()
    for identity, d in book["decisions"].items():
        if d["state"] == "PENDING":
            if not _positive(d["at"]):
                raise ValueError("Invalid pending clock")
            minute = (d["at"] - opening(current)) // MINUTE - 1
            completed = opening(current) + (minute + 1) * MINUTE
            if (minute not in range(30, 345, 5) or d["at"] >= completed + 45000
                    or d["symbol"] not in LISTINGS or identity != f"{minute}:{d['symbol']}"
                    or type(d["score"]) not in (int, float) or not math.isfinite(d["score"])
                    or not _positive(d["expiry"]) or d["expiry"] != completed + MINUTE
                    or not _positive(d["due"]) or d["due"] != completed + 15 * MINUTE):
                raise ValueError("Invalid pending decision")
        if d["state"] == "FILLED":
            key = d["symbol"], d["at"], d["due"]
            if key in fills or not _positive(d["at"]) or not _positive(d["due"]):
                raise ValueError("Ambiguous filled decision")
            fills.add(key)
    seen = set()
    for index, t in enumerate(book["trades"] + book.get("carry", [])):
        carried = index >= len(book["trades"])
        key = t["symbol"], t["opened_ms"]
        if (key in seen or t["symbol"] not in LISTINGS or not _positive(t["buy"])
                or not all(_positive(t[k]) for k in ("signal_ms", "opened_ms", "due_ms"))
                or not math.isfinite(t["score"])):
            raise ValueError("Invalid paper entry")
        seen.add(key)
        day = _day(t["opened_ms"])
        start = opening(day)
        end = start+375*MINUTE
        closed = t["closed_ms"]
        if (not start <= t["signal_ms"] < t["opened_ms"] < t["due_ms"] < end
                or t["opened_ms"] > book["updated_ms"]
                or (not carried and day != current)
                or (carried and (day >= current or closed is None))):
            raise ValueError("Incorrect paper session")
        if not carried:
            fill = t["symbol"], t["signal_ms"], t["due_ms"]
            if fill not in fills:
                raise ValueError("Paper entry without a unique fill")
            fills.remove(fill)
        history = t.get("evidence", [])
        if (not isinstance(history, list) or len(history) > 2 or (legacy and "evidence" in t)
                or (carried and not history) or (closed is None and history) or (closed is not None and
                    (not _positive(closed) or not t["due_ms"] <= closed < end or closed > book["updated_ms"]))):
            raise ValueError("Ambiguous paper closure")
        previous = 0
        for i, item in enumerate(history):
            receipt = item["receipt"]
            stamp = item["recorded_ms"]
            if (not _positive(stamp) or not previous <= stamp <= book["updated_ms"]
                    or digest(receipt) != item["sha256"]
                    or receipt["sell"] != (t["sell"] if i == len(history)-1 else None)):
                raise ValueError("Inconsistent exit evidence")
            _check_receipt(book, t, receipt, stamp)
            previous = stamp
        if t["realized"] is None:
            if t["sell"] is not None or t["fees"] is not None or (closed is not None and not history):
                raise ValueError("Missing exit evidence")
        elif (closed is None or not _positive(t["sell"]) or type(t["realized"]) is not int
              or type(t["fees"]) is not int or (t["realized"], t["fees"]) != net(book["venue"], t["buy"], t["sell"])):
            raise ValueError("Inconsistent paper settlement")
    if fills:
        raise ValueError("Missing filled paper position")
    if legacy:
        book.update(schema=2, carry=[])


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
    blocked = bool(reserved(book))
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
        if take and blocked:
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
    blocked = bool(reserved(book))
    for t in book["trades"]:
        if t["closed_ms"] is not None:
            continue
        symbol = t["symbol"]
        q = good.get(symbol)
        if q and min(q["trade_ms"], q["observed"]) >= t["due_ms"]:
            close(book["venue"], t, q["observed"], q["bid"])
    for d in pending_signals(book):
        s = d["symbol"]
        q = good.get(s)
        if now >= min(d["expiry"], d["due"]) or not active or blocked:
            d["state"] = "BLOCKED"
            book["blocked"] += 1
        elif q and min(q["observed"], q["trade_ms"]) > d["at"]:
            book["trades"].append(enter(s, d, q["observed"], q["ask"]))
            d["state"] = "FILLED"
            blocked = True
    book["updated_ms"] = max(now, book["updated_ms"])
    return good


def project(book, quotes, now):
    floating = realized = 0
    priced = True
    rows = []
    unknown = 0
    for t in book.get("carry", []) + book["trades"]:
        q = quotes.get(t["symbol"])
        day = _day(t["opened_ms"])
        in_session = opening(day) <= now < opening(day)+375*MINUTE
        row = dict(t, mark=None, mark_ms=None, mark_until_ms=None, floating=None,
                   session=str(day), valuation="UNPRICED", exposure="OPEN" if in_session else "UNVERIFIED")
        if t["closed_ms"] is not None:
            row["exposure"] = "CLOSED"
            if t["realized"] is None:
                unknown += 1
            else:
                realized += t["realized"]
                row["valuation"] = "REALIZED"
        elif (in_session and fresh(q, now) and q["venue"] == book["venue"] and q["symbol"] == t["symbol"]
              and q["observed"] >= t["opened_ms"]):
            value, fees = net(book["venue"], t["buy"], q["bid"])
            row.update(mark=q["bid"], mark_ms=q["observed"], mark_until_ms=q["trade_ms"]+10000,
                       floating=value, fees=fees, valuation="MARKED")
            floating += value
        else:
            priced = False
        rows.append(row)
    return dict(venue=book["venue"], day=book["day"], model=book["model"], trades=rows, scored=book["scored"],
                signals=book["signals"], last_scan=book["last_scan"], blocked=book["blocked"],
                pending=len(pending_signals(book)), realized=realized, floating=floating if priced else None,
                closed_unpriced=unknown, complete=priced and not unknown, reserved=reserved(book))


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
