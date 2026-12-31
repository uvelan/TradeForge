"""Projection of a sealed V3.1 decision stream. No execution or account access."""

from collections import Counter, defaultdict

from ..receipts._checks import check, clock, identifier, integer

BOOKS = ("Gap Retest", "Trend Alignment", "Hold Limit", "Exposure Guard")


def chronology(events, cutoff):
    """Keep the immutable cutoff independent of subsequent lifecycle evidence.

    The caller authenticates the source and supplies its durable sequence.
    Never use file order as a tie breaker or a timestamp for missing evidence.
    """
    clock(cutoff)
    verified, late, unknown = [], [], []
    for event in events:
        at, receipt, seq = (event.get(k) for k in ("event_ms", "received_ms", "sequence"))
        if not all(type(t) is int and t >= 0 for t in (at, receipt, seq)) or receipt < at:
            unknown.append(event)
        elif receipt > cutoff:
            late.append(event)
        else:
            verified.append(event)
    for group in (verified, late):
        group.sort(key=lambda e: (e["received_ms"], e["sequence"]))
        seen = {}
        for e in group:
            key = identifier(e["id"])
            if key in seen:
                check(seen[key] == e, "conflicting evidence")
            seen[key] = e
        group[:] = seen.values()
        check(len({e["sequence"] for e in group}) == len(group), "ambiguous sequence")
        check(
            all(a["sequence"] < b["sequence"] for a, b in zip(group, group[1:], strict=False)), "receipt order conflict"
        )
    check(not {e["id"] for e in verified}.intersection(e["id"] for e in late), "conflicting evidence")
    if verified and late:
        check(verified[-1]["sequence"] < late[0]["sequence"], "receipt order conflict")
    return dict(
        verified=verified,
        count=None if unknown else len(verified),
        unknown=unknown,
        addendum=dict(cutoff_ms=cutoff, evidence=late, unresolved=bool(late or unknown)),
    )


def money(book, trades):
    check(book in BOOKS, "unsupported book")
    seen = set()
    gross = fees = net = 0
    for trade in trades:
        check(trade["branch"] == book and trade["currency"] == "USD", "mixed ledger")
        check(trade["parent"] not in seen, "copied path")
        seen.add(trade["parent"])
        gross += integer(trade["gross_cents"])
        fees += integer(trade["fees_cents"])
        net += integer(trade["net_cents"])
        check(gross - fees == net and trade["fees_cents"] >= 0, "accounting discrepancy")
    return dict(currency="USD", gross_cents=gross, fees_cents=fees, net_cents=net)


def ledger(name, rows, formations, cutoff, samples, limit, *, entry_cutoff=None, rollover=None):
    check(name in BOOKS, "unknown policy")
    postings, outcomes, actions, trades = [], {}, defaultdict(list), []
    attempts = set()
    expiries = {}
    cash = limit["capital_cents"]
    previous = (-1, -1)
    for ref, row in rows:
        check(row["branch"] == name and row.get("currency", "USD") == "USD", "crossed ledgers")
        parent = row["parent"]
        check(parent in formations, "orphan decision")
        form = formations[parent]
        pair = form["instrument"]
        if row["kind"] == "posting":
            check(parent not in outcomes, "post-terminal mutation")
            tick = row["tick"]
            when = (clock(tick["ms"]), integer(tick["seq"]))
            check(
                previous <= when
                and when[0] in samples
                and when[0] <= cutoff
                and integer(row["revision"]) == len(postings) + 1,
                "posting order",
            )
            previous = when
            action = row["action"]
            history = actions[parent]
            last = history[-1]["action"] if history else None
            allowed = {
                None: ("RESERVED",),
                "RESERVED": ("OPEN", "CANCELLED"),
                "OPEN": ("CLOSED", "UNPRICED"),
                "UNPRICED": ("CLOSED",),
            }
            check(action in allowed.get(last, ()), "posting transition")
            at = None
            if row["quote_id"]:
                symbol, stamp = row["quote_id"].rsplit("-", 1)
                at = clock(int(stamp))
                check(symbol == pair and samples[when[0]].get(pair) == at <= when[0], "unverified quote")
            if action in ("RESERVED", "OPEN", "CLOSED"):
                check(at is not None, "missing quote")
            if action == "RESERVED":
                check(clock(form["close_ms"]) <= at <= when[0], "reservation before formation")
                check(when[0] < form["close_ms"] + 60_000, "expired formation")
                expiry = when[0] + 30_000
                if entry_cutoff is not None:
                    expiry = min(expiry, clock(entry_cutoff))
                if rollover is not None and when[0] < clock(rollover) + 300_000:
                    expiry = min(expiry, rollover - 300_000)
                check(when[0] + 250 < expiry, "fill chronology")
                check(pair not in attempts, "repeated attempt")
                attempts.add(pair)
                expiries[parent] = expiry
            if action == "OPEN":
                latency = integer(limit["latency_ms"])
                submitted = history[0]["received_ms"]
                check(latency == 250 and at >= submitted + latency and when[0] < expiries[parent], "fill chronology")
                cash -= limit["fee_cents"]
            if action != "CLOSED":
                check(row["cash_cents"] == cash, "cash discrepancy")
            cash = integer(row["cash_cents"])
            posting = dict(row, receipt=ref, observed_ms=at, received_ms=when[0])
            postings.append(posting)
            history.append(posting)
            continue
        check(
            row["kind"] == "result" and parent not in outcomes and row["at_ms"] == form["close_ms"], "ambiguous result"
        )
        history = actions[parent]
        reason = identifier(row["reason"])
        outcomes[parent] = dict(
            receipt=ref,
            pair=pair,
            primary=reason,
            secondary=row.get("secondary", []),
            pre_decision_permission=None,
            reserved=bool(history),
            postings=[p["revision"] for p in history],
        )
        if row["status"] == "no_trade":
            check(
                not history or (history[-1]["action"] == "CANCELLED" and history[-1]["reason"] == reason),
                "missing disposition",
            )
            continue
        check(row["status"] == "settled" and history and history[-1]["action"] == "CLOSED", "unverified closure")
        opening, close = history[1], history[-1]
        check(
            opening["action"] == "OPEN"
            and row["entry_ms"] == opening["observed_ms"]
            and row["exit_ms"] == close["observed_ms"]
            and row["posted_ms"] == close["received_ms"]
            and row["entry_ms"] < row["exit_ms"]
            and (history[-2]["action"] != "UNPRICED" or history[-2]["received_ms"] < row["exit_ms"])
            and reason == close["reason"],
            "fill chronology",
        )
        sign = {"BUY": 1, "SELL": -1}[form["side"]]
        gross = sign * (integer(row["exit_price"]) - integer(row["entry_price"]))
        check(gross == row["gross_cents"] and row["fees_cents"] == 2 * limit["fee_cents"], "fill costs")
        before = postings[close["revision"] - 2]["cash_cents"]
        check(before + gross - limit["fee_cents"] == close["cash_cents"], "closing cash")
        trades.append(
            dict(
                row,
                receipt=ref,
                currency="USD",
                pair=pair,
                entry_received_ms=opening["received_ms"],
                overrun_cents=max(0, -integer(row["net_cents"]) - 109),
            )
        )
    check(outcomes.keys() == formations.keys(), "missing outcomes")
    totals = money(name, trades)
    check(cash == limit["capital_cents"] + totals["net_cents"], "unexplained cash")
    return dict(
        **totals,
        outcomes=outcomes,
        reasons=dict(Counter(r["primary"] for r in outcomes.values())),
        postings=postings,
        actions=dict(Counter(p["action"] for p in postings)),
        trades=trades,
        attempts_used=sorted(attempts),
    )
