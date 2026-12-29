"""Verify sealed comparison extracts. Writes a deterministic JSON report to stdout."""
import argparse
import csv
import io
import json
import sys
from hashlib import sha256
from pathlib import Path

from research_backend.app.replay import coverage, receipts
from research_backend.app.replay.contracts import SOURCES, snapshot


def limitations() -> dict:
    """Reviewed parents cannot establish the set of all eligible formations."""
    return {
        "expected_active_boundaries": None,
        "valid_assessments": None,
        "formation_coverage": None,
        "missing": ["pre_filter_calendar", "complete_quote_path", "publication_sequence",
                    "consumer_delivery", "decision_tick_order"],
        "blocked": {
            "wait_only": "delivery_unknown",
            "matched_time_selection": "delivery_unknown",
            "chronological_counterfactual": "opportunity_and_quote_coverage_unknown",
            "promotion": "interrupted_session",
        },
    }


def diagnostic(error: Exception) -> str:
    if isinstance(error, OSError):
        return "INPUT_UNREADABLE"
    message = str(error)
    for label, terms in {
        "PIN_MISMATCH": ("untrusted", "manifest hash"),
        "SNAPSHOT_INTEGRITY": ("snapshot", "inventory"),
        "DUPLICATE_KEY": ("duplicate",),
        "INVALID_CHRONOLOGY": ("clock", "expiry", "chronology", "time order"),
        "INVALID_JOIN": ("parent", "link", "join", "orphan", "unmatched"),
        "MISSING_RECEIPT": ("missing or malformed receipt", "incomplete", "missing"),
        "LEDGER_MISMATCH": ("reservation", "net", "balance", "cash", "fee", "posting"),
    }.items():
        if any(term in message for term in terms):
            return label
    return "INVALID_EVIDENCE_SCHEMA"


def report(raw: dict[str, bytes]) -> dict:
    projection = coverage.verify(raw)
    ledger = receipts.reconcile({key: raw[key] for key in SOURCES})
    accounts = {(b["family"], b["legacy_id"]): b for b in ledger["books"]}
    names = {(r["source_family"], r["legacy_id"]): r["display_name"] for r in projection["roles"]}
    if accounts.keys() != names.keys():
        raise ValueError("inconsistent portfolio inventory")
    holds = {(r["family"], r["legacy_id"], r["parent"]): r for r in ledger["reservations"]}
    if len(holds) != len(ledger["reservations"]):
        raise ValueError("duplicate parent reservation")
    seen = set()
    for row in csv.DictReader(io.StringIO(raw["reservations.csv"].decode("utf-8-sig"))):
        key = (*row["book"].rsplit(" ", 1), row["parent"])
        held = holds.get(key)
        if key in seen or not held:
            raise ValueError("unmatched reservation")
        seen.add(key)
        net = int(row["net_cents"]) if row["net_cents"] else None
        if (held["link"], held["outcome"], held["net_cents"]) != (row["link"], row["outcome"], net):
            raise ValueError("reservation outcome disagrees with ledger")
    if seen != holds.keys():
        raise ValueError("reservation export incomplete")
    baseline = {family: {p for f, k, p in holds if family == f and names[f, k] == "Gap Retest"}
                for family in ("Original", "V3")}
    original, overnight = baseline.values()
    return dict(version=1, mode="observed", ledger=ledger, coverage=projection, limitations=limitations(),
                gap_retest=dict(shared=sorted(original & overnight), original_only=sorted(original - overnight),
                                overnight_only=sorted(overnight - original)),
                provenance={k: sha256(data).hexdigest() for k, data in sorted(raw.items())})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--manifest-digest", required=True)
    parser.add_argument("--names-digest", required=True)
    args = parser.parse_args()
    try:
        raw = snapshot(args.snapshot, manifest_digest=args.manifest_digest, names_digest=args.names_digest)
        payload = json.dumps(report(raw), sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (OSError, ValueError, KeyError, IndexError, TypeError, csv.Error, OverflowError) as exc:
        # Never echo raw payloads, paths, grant IDs or provider errors.
        print(f"QUARANTINE: {diagnostic(exc)}", file=sys.stderr)
        return 2
    print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
