"""The comparison manifest binds six native sources and four tabular projections."""

import csv
import io
import json
import re
from hashlib import sha256

SOURCES = {"Original", "V3", "launch.json", "deadline.json", "reconciliation.csv", "protection/verified-exits.csv"}
REGISTRY = "strategy-names.csv"
ARMS = {"Original": "ABCDEF", "V3": "ABCDEFGHIJKL"}
BOOKS = tuple(f"{family} {arm}" for family, arms in ARMS.items() for arm in arms)
COLUMNS = {
    "agents.csv": (
        "book role parents control passes skip invalid missing median_completion_s reservations risk_rejects "
        "other_cancels peak_holds peak_open fills stops recovered stop_cents recovery_cents gross_cents "
        "fees_cents net_cents closed_drawdown_cents worst_trade_cents"
    ).split(),
    "parents.csv": (
        "parent ist pair side fields seq_equal quote_delta_ms context_moves_equal ml ml_finish_delta_ms "
        "gemma gemma_finish_delta_ms bonsai bonsai_finish_delta_ms"
    ).split()
    + list(BOOKS),
    "reservations.csv": (
        "book parent pair side setup_ist link reserved_ist risk_cents outcome entry_quote_ist exit_quote_ist "
        "posted_ist signature gross_cents fees_cents net_cents"
    ).split(),
    "decisions.csv": (
        "book parent ist pair side review reason completion_from_close_ms event_hints reservation outcome net_cents"
    ).split(),
}
ROLE_COLUMNS = "source_family legacy_id role_key display_name proposed_use".split()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def _object(items):
    result = dict(items)
    check(len(result) == len(items), "duplicate JSON member")
    return result


def _invalid_number(_):
    raise ValueError("invalid JSON number")


def _json(data):
    result = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_object, parse_constant=_invalid_number)
    check(isinstance(result, dict), "object required")
    return result


def _table(data, columns):
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    check(next(rows, None) == columns, "unexpected columns")
    return [dict(zip(columns, row, strict=True)) for row in rows]


def _roles(data):
    rows = {}
    for row in _table(data, ROLE_COLUMNS):
        book = f"{row['source_family']} {row['legacy_id']}"
        check(book in BOOKS and book not in rows, "ambiguous role assignment")
        check(re.fullmatch(r"[A-Za-z0-9]+(?: [A-Za-z0-9]+)*", row["display_name"]), "invalid role name")
        check(re.fullmatch(r"[a-z]+(?: [a-z]+)*", row["proposed_use"]), "invalid proposed use")
        check(row["role_key"] == row["display_name"].lower().replace(" ", "_"), "role key mismatch")
        rows[book] = row
    check(rows.keys() == set(BOOKS), "missing role")
    check(len({row["role_key"] for row in rows.values()}) == len(ARMS["V3"]), "role collision")
    for arm in ARMS["Original"]:
        for field in ("role_key", "display_name"):
            check(rows[f"Original {arm}"][field] == rows[f"V3 {arm}"][field], "role changed between families")
    return [rows[book] for book in BOOKS]


def unpack(raw):
    check(raw.keys() == SOURCES | COLUMNS.keys() | {"manifest.json", REGISTRY}, "incomplete or extra inputs")
    hashes = {name: sha256(value).hexdigest() for name, value in raw.items()}
    manifest = _json(raw["manifest.json"])
    for field, names in (("source_sha256", SOURCES), ("output_sha256", COLUMNS)):
        check(manifest[field] == {name: hashes[name] for name in names}, "manifest hash mismatch")
    counts = manifest["row_counts"]
    check(counts.keys() == COLUMNS.keys(), "unexpected row counts")
    tables = {}
    for name, columns in COLUMNS.items():
        rows = _table(raw[name], columns)
        check(type(counts[name]) is int and counts[name] == len(rows), "manifest count mismatch")
        tables[name] = rows
    sessions = {family: _json(raw[family]) for family in ARMS}
    for family, session in sessions.items():
        check(session["books"].keys() == set(ARMS[family]), "wrong book set")
        check(session["diagnostic_only"] is True and session["order_authority"] is False, "outside paper scope")
    check(sessions["Original"]["config"] == sessions["V3"]["config"], "config mismatch")
    return sessions, tables, _roles(raw[REGISTRY]), hashes
