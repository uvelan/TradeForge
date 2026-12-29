"""Reconcile stopped FX paper books from authenticated bytes without reading any external state."""
import csv
from collections import Counter

from ._checks import InvalidReceipt, check, clock, cutoff_ms, document, identifier, index, integer, table
from ._ledger import RECON_NUMBERS, parents, replay_book

_FAMILIES = {"Original": ("fx-comparison", 2, "ABCDEF"), "V3": ("fx-overnight", 3, "ABCDEFGHIJKL")}
_EXITS = "family book pair side entered_ist exit_quote_ist exit_posted_ist trigger".split()
_AMOUNTS = "quantity gross_cents fees_cents net_cents".split()


def _totals(books, reservations):
    outcomes = Counter(r["outcome"] for r in reservations)
    links = Counter(r["link"] for r in reservations)
    closed = sum(b["closed"] for b in books)
    return dict(books=len(books), reservations=len(reservations), direct=links["direct"], inferred=links["inferred"],
                risk_rejects=outcomes["RISK_INCREASE"], other_cancels=len(reservations)-closed-outcomes["RISK_INCREASE"],
                fills=closed, closed=closed, stops=outcomes["stop"], recovered=outcomes["recovery"],
                formations=len({r["parent"] for r in reservations if r["net_cents"] is not None}))


def _reconcile(raw):
    launch, deadline = document(raw["launch.json"]), document(raw["deadline.json"])
    cutoff = cutoff_ms(deadline["cutoff"])
    refs = index(((r["family"], r["book"]), r)
                 for r in table(raw["reconciliation.csv"], ["family", "book", "matches"], RECON_NUMBERS))
    expected = Counter(tuple(r[k] for k in _EXITS + _AMOUNTS)
                       for r in table(raw["protection/verified-exits.csv"], _EXITS, _AMOUNTS))
    recoveries = Counter()
    books, reservations = [], []
    for family, (folder, version, arms) in _FAMILIES.items():
        session = document(raw[family])
        last = deadline["last_in_window"][folder]
        check(integer(session["version"]) == version and sorted(session["books"]) == list(arms), "invalid schema")
        check(session["diagnostic_only"] is True and session["order_authority"] is False
              and session["status"] == last["phase"] == "STOPPED", "invalid paper scope")
        check(session["run"] == identifier(launch["run"])
              and session["config"]["registry_id"] == identifier(launch["registry"]), "run mismatch")
        check(clock(session["started_ms"]) <= clock(session["updated_ms"]) <= cutoff, "session clock")
        if family == "Original":
            config = session["config"]
            lookup = parents(session)
            keys = sorted(lookup, key=lambda k: (k[1], k[0], k[2]))
            labels = {lookup[key]: f"P{n:02d}" for n, key in enumerate(keys, 1)}
        else:
            check(config == session["config"] and lookup == parents(session), "paired session mismatch")
        family_books, family_rows = [], []
        for arm in arms:
            book, rows = replay_book(session, family, folder, arm, lookup, labels, refs.pop((folder, arm)), recoveries)
            family_books.append(book)
            family_rows.extend(rows)
        totals = _totals(family_books, family_rows)
        for field, key in (("orders", "reservations"), ("fills", "fills"), ("closures", "closed"),
                           ("rejected", "risk_rejects")):
            check(integer(last[field]) == totals[key], "deadline mismatch")
        books.extend(family_books)
        reservations.extend(family_rows)
    # The combined reconciliation export can also contain two unrelated India venue rows.
    check(refs.keys() <= {("NSE", ""), ("BSE", "")}, "unmatched reconciliation")
    check(expected == recoveries, "unmatched recovery")
    return dict(books=books, reservations=reservations, totals=_totals(books, reservations))


def reconcile(raw: dict[str, bytes]) -> dict:
    """Return anonymized receipt summaries. Caller must authenticate all six source files first."""
    try:
        return _reconcile(raw)
    except InvalidReceipt:
        raise
    except (LookupError, ValueError, TypeError, AttributeError, OverflowError, RecursionError, csv.Error):
        # Parser errors and failed joins can include raw evidence. Drop the exception context.
        pass
    raise InvalidReceipt("missing or malformed receipt")
