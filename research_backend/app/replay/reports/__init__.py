"""Offline read-only projection. No provider, startup or live account dependencies."""
import csv
import io
import json
import re
from hashlib import sha256

from ..coverage import verify
from ..coverage._bundle import BOOKS
from ..receipts import _totals, reconcile
from ..receipts._checks import check, clock, cutoff_ms, document, index, integer
from ..receipts._ledger import CANCEL_REASONS
from ._examples import KEYS, NAMES, PARENTS, VIEWS, synthetic
from .status import Health, Pool, Research, Surveillance

__all__ = ["Health", "Pool", "Research", "Surveillance", "project", "synthetic"]


def _digest(value: object) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _metadata(sources: dict[str, bytes], report: dict) -> tuple[dict, dict, int, dict]:
    check({k: sha256(v).hexdigest() for k, v in sources.items()} == report["provenance"], "source mismatch")
    check(_digest(verify(sources)) == _digest(report["coverage"])
          and _digest(reconcile(sources)) == _digest(report["ledger"]), "unverified report")
    deadline = document(sources["deadline.json"])
    cutoff = cutoff_ms(deadline["cutoff"])
    observed = deadline["last_in_window"]["at"]
    check(type(observed) in (float, int) and 0 <= observed * 1000 <= cutoff, "invalid observation clock")
    # C1 verifies these per-book event codes against the unique symbol and bar close.
    # Context is never promoted into a cause of non-participation.
    events = csv.DictReader(io.StringIO(sources["decisions.csv"].decode("utf-8-sig"), newline=""), strict=True)
    hints = {(r["book"], r["parent"]): r["event_hints"] for r in events if r["event_hints"] in ("PAUSED", "STALE")}
    by_family = {}
    latest = 0
    counts = dict.fromkeys(("open", "pending", "unsettled", "closed"), 0)
    for family, folder in (("Original", "fx-comparison"), ("V3", "fx-overnight")):
        native = document(sources[family])
        latest = max(latest, clock(native["updated_ms"]))
        # The model pin in overnight research belongs to the quantitative arm.
        # It does not identify either language reviewer.
        by_family[family] = (_digest(native["run"])[:16], _digest([native["version"], native["config"]])[:16],
                             clock(native["started_ms"]), clock(native["updated_ms"]))
        last = deadline["last_in_window"][folder]
        for key in counts:
            value = integer(last["closures" if key == "closed" else key])
            check(value >= 0, "invalid deadline count")
            counts[key] += value
    balance = dict(at_ms=int(observed * 1000), **counts, recovered=None, digest=report["provenance"]["deadline.json"])
    return by_family, balance, latest, hints


def _projection(report: dict, sources: dict[str, bytes] | None, surveillance: Surveillance | None) -> dict:
    check(integer(report["version"]) == 1 and report["mode"] == "observed", "unknown report")
    coverage, ledger = report["coverage"], report["ledger"]
    check(_digest({k: v for k, v in coverage.items() if k != "digest"}) == coverage["digest"]
          and coverage["hashes"] == report["provenance"], "invalid provenance")
    for family in ("Original", "V3"):
        check(re.fullmatch("[a-f0-9]{64}", report["provenance"][family]), "invalid source pin")
    check(all(report["limitations"][k] is None for k in (
        "expected_active_boundaries", "valid_assessments", "formation_coverage")), "unsupported formation coverage")
    names = index(((r["source_family"], r["legacy_id"]), r["display_name"]) for r in coverage["roles"])
    parents = index((p["parent"], p) for p in coverage["parents"])
    decisions = index(((d["book"], d["parent"]), d) for d in coverage["decisions"])
    books = index(((b["family"], b["legacy_id"]), b) for b in ledger["books"])
    orders = index(((o["family"], o["legacy_id"], o["parent"]), o) for o in ledger["reservations"])
    check(names.keys() == books.keys() == {tuple(k.split()) for k in BOOKS}
          and set(PARENTS) <= parents.keys()
          and decisions.keys() == {(k, p) for k in BOOKS for p in parents}, "incomplete report")
    totals = coverage["totals"]
    check(integer(totals["parents"]) == len(parents) and integer(totals["decisions"]) == len(decisions)
          and integer(totals["reservations"]) == len(orders)
          and _digest(ledger["totals"]) == _digest(_totals(ledger["books"], ledger["reservations"])), "count mismatch")
    for (family, arm, parent), order in orders.items():
        check((family, arm) in books and parent in parents, "orphan order")
        check(order["link"] == ("inferred" if family == "Original" else "direct")
              and order["outcome"] in CANCEL_REASONS | {"stop", "recovery", "RISK_INCREASE"}, "invalid receipt")
        if order["outcome"] in ("stop", "recovery"):
            integer(order["net_cents"])
        else:
            check(order["net_cents"] is None, "cancelled cash")
    for (family, arm), book in books.items():
        closed = [o["net_cents"] for (f, a, _), o in orders.items()
                  if (family, arm) == (f, a) and o["net_cents"] is not None]
        check(integer(book["net_cents"]) == sum(closed)
              and integer(book["fills"]) == integer(book["closed"]) == len(closed)
              and all(integer(book[k]) == 0 for k in ("pending", "unsettled", "open")), "invalid final ledger")
    for (book_label, p), d in decisions.items():
        family, arm = book_label.split()
        order = orders.get((family, arm, p))
        check(d["reservation"] == (order["link"] if order else "none")
              and (not order or d["review"] in ("control", "pass")), "order mismatch")
        check(d["review"] in ("control", "pass", "skip", "invalid", "missing") and (arm == "A") == (d["review"] == "control")
              and d["delivery"] == ("not_required" if arm == "A" else "unknown")
              and d["hypothetical_return"] is None, "invalid decision")
        if d["review"] in ("missing", "control"):
            check(d["completion_from_close_ms"] is None, "unexpected completion")
        else:
            clock(d["completion_from_close_ms"])

    metadata: dict = {}
    hints: dict = {}
    deadline = dict.fromkeys(("at_ms", "open", "pending", "unsettled", "closed", "recovered", "digest"))
    settled_at = None
    if sources is not None:
        metadata, deadline, settled_at, hints = _metadata(sources, report)
    windows = []
    for family, arms in (("Original", "ABCDEF"), ("V3", "ABCDEFGHIJKL")):
        check(all(names[family, arm] == NAMES[arm] for arm in arms), "unknown strategy binding")
        start, stop = metadata[family][2:] if family in metadata else (None, None)
        windows.append(dict(family=family, start_ms=start, stop_ms=stop, slots=None, service_missing=None,
                            feed_missing=None, closures=None, closed=sum(books[family, arm]["closed"] for arm in arms),
                            books=[dict(name=NAMES[arm], net_cents=books[family, arm]["net_cents"]) for arm in arms]))
    examples = []
    for key in PARENTS:
        parent = parents[key]
        check(type(parent["facts_equal"]) is bool and type(parent["seq_equal"]) is bool, "invalid parent flags")
        rows = []
        for family, arm in KEYS:
            d = decisions[f"{family} {arm}", key]
            order = orders.get((family, arm, key))
            run, policy = metadata.get(family, (None, None))[:2]
            rows.append(dict(
                family=family, legacy_id=arm, name=VIEWS[arm], run=run, policy=policy, model=None,
                receipt=_digest([report["provenance"][family], family, arm, key, d, order]), scope="FX paper",
                vote=d["review"], finish_ms=d["completion_from_close_ms"], delivery=d["delivery"], visible_ms=None,
                event_hint=hints.get((d["book"], key)) if order is None else None,
                link=d["reservation"], outcome=order["outcome"] if order else "none",
                net_cents=order["net_cents"] if order else None))
        examples.append(dict(parent=key, close_ms=clock(parent["close_ms"]), facts_equal=parent["facts_equal"],
                             seq_equal=parent["seq_equal"], rows=rows))
    final = ledger["totals"]
    settlement = dict(at_ms=settled_at, open=0, pending=0, unsettled=0, closed=final["closed"],
                      recovered=final["recovered"], digest=_digest(ledger))
    if surveillance is None:
        surveillance = Surveillance(as_of_ms=deadline["at_ms"])
    check(type(surveillance) is Surveillance, "invalid surveillance")
    return dict(version=1, mode="observed", **surveillance.export(), examples=examples, windows=windows,
                coverage=dict(reviewed=len(parents), decisions=len(decisions), expected=None, assessed=None),
                deadline=deadline, settlement=settlement)


def project(report: dict, *, sources: dict[str, bytes] | None = None, surveillance: Surveillance | None = None) -> dict:
    """Accept a verified C1 report. Optionally re-verify authenticated sources and attach health separately."""
    try:
        return _projection(report, sources, surveillance)
    except (TypeError, ValueError, LookupError, AttributeError, OverflowError, RecursionError, csv.Error):
        raise ValueError("operator evidence unavailable") from None
