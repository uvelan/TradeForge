"""Read-only evidence coverage for comparison archives. No execution or outcome inference."""

import csv
import json
from collections import Counter
from hashlib import sha256
from statistics import median

from ._bundle import BOOKS, check, unpack
from ._reviews import compare, gate, indexed, paired

LEGACY_NAMES = (
    "Control",
    "ML",
    "ML + Gemma",
    "ML + both",
    "Gemma",
    "Bonsai",
    "Debate",
    "Quant",
    "Timed unanimity",
    "Risk overlay",
    "Regime",
    "Ensemble",
)


def _decision(session, arm, key, parent, row, reservation):
    book = row["book"]
    record = session["reviews"][key]
    review, reason, lag = gate(record, arm)
    hints = {
        event["reason"]
        for event in session["books"][arm]["events"]
        if event.get("close_ms") == record["facts"]["close_ms"]
        and event["symbol"] == parent["pair"]
        and event.get("reason")
    }
    compare(
        row,
        ist=parent["ist"],
        pair=parent["pair"],
        side=parent["side"],
        review=review,
        reason=reason,
        completion_from_close_ms="" if lag is None else lag,
        event_hints=" ".join(sorted(hints)),
    )
    if reservation is None:
        compare(row, reservation="none", outcome="no reservation", net_cents="")
        check(parent[book] == "none", "unexpected parent outcome")
    else:
        check(review in ("control", "pass"), "reservation without approval")
        link = "direct" if book.startswith("V3 ") else "inferred"
        compare(reservation, pair=parent["pair"], side=parent["side"], setup_ist=parent["ist"], link=link)
        check(parent[book] == reservation["outcome"] and parent[book] not in ("", "none"), "reservation mismatch")
        compare(row, reservation=link, outcome=parent[book], net_cents=reservation["net_cents"])
    return dict(
        book=book,
        parent=parent["parent"],
        review=review,
        completion_from_close_ms=lag,
        reservation=row["reservation"],
        delivery="not_required" if review == "control" else "unknown",
        hypothetical_return=None,
    )


def _check_agent(agent, reviews, orders):
    arm = agent["book"].split()[1]
    counts = Counter(row["review"] for row in reviews)
    delays = [row["completion_from_close_ms"] for row in reviews if row["completion_from_close_ms"] is not None]
    outcomes = Counter(order["outcome"] for order in orders)
    fills = outcomes["stop"] + outcomes["recovery"]
    net = Counter()
    fees = 0
    trades = []
    for order in orders:
        if order["outcome"] in ("stop", "recovery"):
            value = int(order["net_cents"])
            cost = int(order["fees_cents"])
            check(order["signature"] and value + cost == int(order["gross_cents"]), "invalid fill evidence")
            net[order["outcome"]] += value
            fees += cost
            trades.append(value)
        else:
            compare(order, signature="", gross_cents="", fees_cents="", net_cents="")
    compare(
        agent,
        role=LEGACY_NAMES[ord(arm) - ord("A")],
        parents=len(reviews),
        control=counts["control"],
        passes=counts["pass"],
        skip=counts["skip"],
        invalid=counts["invalid"],
        missing=counts["missing"],
        median_completion_s=round(median(delays) / 1000, 3) if delays else "",
        reservations=len(orders),
        risk_rejects=outcomes["RISK_INCREASE"],
        other_cancels=len(orders) - fills - outcomes["RISK_INCREASE"],
        fills=fills,
        stops=outcomes["stop"],
        recovered=outcomes["recovery"],
        stop_cents=net["stop"],
        recovery_cents=net["recovery"],
        gross_cents=sum(trades) + fees,
        fees_cents=fees,
        net_cents=sum(trades),
        worst_trade_cents=min(trades, default=""),
    )


def _verify(raw):
    sessions, tables, roles, hashes = unpack(raw)
    agents = indexed(tables["agents.csv"], "book")
    orders = indexed(tables["reservations.csv"], "book", "parent")
    matrix = indexed(tables["decisions.csv"], "book", "parent")
    pairs = list(paired(sessions, tables["parents.csv"]))
    parents = [p for _, _, p in pairs]
    check(len(agents) == len(BOOKS) and len(matrix) == len(parents) * len(BOOKS), "incomplete decision grid")
    check(orders.keys() <= matrix.keys(), "orphan reservation")
    decisions = []
    for book in BOOKS:
        family, arm = book.split()
        reviews = []
        for key, row, parent in pairs:
            entry = (book, parent["parent"])
            decision = _decision(sessions[family], arm, key, row, matrix[entry], orders.get(entry))
            if decision["review"] == "missing":
                parent["missing"].append(book)
            reviews.append(decision)
        _check_agent(agents[book,], reviews, [order for (name, _), order in orders.items() if name == book])
        decisions.extend(reviews)

    old, new = ({label for name, label in orders if name == book} for book in ("Original A", "V3 A"))
    flags = dict(
        facts_or_sequence=[p["parent"] for p in parents if not (p["facts_equal"] and p["seq_equal"])],
        context_moves=[p["parent"] for p in parents if not p["context_moves_equal"]],
        asymmetric_baseline=[p["parent"] for p in parents if p["parent"] in old ^ new],
    )
    totals = dict(
        parents=len(parents),
        closes=len({p["close_ms"] for p in parents}),
        matching_facts_sequence=len(parents) - len(flags["facts_or_sequence"]),
        roles=len(roles),
        decisions=len(decisions),
        reservations=len(orders),
        unknown_delivery=sum(d["delivery"] == "unknown" for d in decisions),
        missing=sum(len(p["missing"]) for p in parents),
        shared_baseline=len(old & new),
    )
    report = dict(totals=totals, flags=flags, parents=parents, roles=roles, decisions=decisions, hashes=hashes)
    report["digest"] = sha256(json.dumps(report, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return report


def verify(raw: dict[str, bytes]) -> dict:
    """Verify a caller-authenticated bundle. Hashes alone cannot establish provenance."""
    try:
        return _verify(raw)
    except (KeyError, TypeError, IndexError, AttributeError, csv.Error, OverflowError) as exc:
        raise ValueError("malformed comparison evidence") from exc
