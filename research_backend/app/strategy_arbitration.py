"""Deterministic signal arbitration. No market reads, capital checks or order authority."""

from collections import Counter, defaultdict
import re


_HEX = re.compile("[a-f0-9]{64}")
_CODE = re.compile("[A-Z][A-Z0-9_]{0,63}")
_FIELDS = ("identity", "definition", "version", "cutoff_ms", "priority", "status", "side", "reason")
_KEYS = frozenset(_FIELDS)
_NORMAL = ("SIGNAL", "NO_SIGNAL", "EXCLUDED")
_FILTERS = ("SPREAD_FILTER", "MOVE_FILTER", "PEER_FILTER")


def _valid(row):
    if type(row) is not dict or row.keys() != _KEYS:
        return False
    side, reason = row["side"], row["reason"]
    return (all(type(row[k]) is str and _HEX.fullmatch(row[k]) for k in ("identity", "definition"))
            and all(type(row[k]) is int and 0 <= row[k] < 2**53 for k in ("cutoff_ms", "priority"))
            and all(type(row[k]) is str and _CODE.fullmatch(row[k]) for k in ("version", "status"))
            and (side is None or type(side) is str and side in ("BUY", "SELL"))
            and (reason is None or type(reason) is str and _CODE.fullmatch(reason)))


def _key(r):
    # Also orders conflicting completions of one version, independently of their arrival order.
    return (r["priority"], r["version"], r["cutoff_ms"], r["definition"], r["status"],
            r["side"] or "", r["reason"] or "")


def _consistent(row):
    status, side, reason = row["status"], row["side"], row["reason"]
    if status == "SIGNAL":
        return side is not None and reason is None
    if side is not None:
        return False
    if status == "NO_SIGNAL":
        return reason is None or reason in _FILTERS
    return reason not in ("SIGNAL", "NO_SIGNAL") and reason not in _FILTERS


def _resolve(rows):
    enabled = [r for r in rows if r["status"] != "EXCLUDED"]
    cutoffs = {r["cutoff_ms"] for r in enabled or rows}
    outcomes = defaultdict(set)
    for r in enabled:
        outcomes[r["definition"]].add((r["priority"], r["status"], r["side"], r["reason"]))

    blockers = []
    if enabled and len(cutoffs) != 1:
        blockers.append("CUTOFF_MISMATCH")
    # Exact retries have already collapsed. Remaining repeated versions necessarily
    # differ in at least one field. Each enabled definition must have one trusted
    # priority. Without that agreement a copy could either promote or demote it.
    versions = Counter(r["version"] for r in rows)
    conflicts = {r["definition"] for r in rows
                 if versions[r["version"]] > 1 or len(outcomes[r["definition"]]) > 1}
    if conflicts:
        blockers.append("DUPLICATE_CONFLICT")
    if not all(_consistent(r) for r in rows):
        blockers.append("INVALID_OUTCOME")
    for r in enabled:
        if r["status"] not in _NORMAL:
            code = r["reason"] or r["status"]
            blockers.append(r["status"] if code in _NORMAL else code)
    signals = [r for r in enabled if r["status"] == "SIGNAL"]
    if len({r["side"] for r in signals}) > 1:
        blockers.append("CONFLICTING_SIGNALS")

    # The lexical display name is not a ranking input. A renamed alias must
    # leave the selected definition, signal and capital order unchanged.
    canonical = {}
    for r in enabled:
        canonical.setdefault(r["definition"], r)
    winner = None
    if signals and not blockers:
        candidates = (r for r in canonical.values() if r["status"] == "SIGNAL")
        winner = min(candidates, key=lambda r: (r["priority"], r["definition"]))

    members = []
    for r in rows:
        representative = canonical.get(r["definition"])
        if r["definition"] in conflicts:
            disposition = "DUPLICATE_CONFLICT"
            representative = None
        elif r["status"] == "EXCLUDED":
            disposition = "EXCLUDED"
            representative = None
        elif r is not representative:
            disposition = "ALIAS"
        elif r["status"] != "SIGNAL":
            disposition = r["status"]
        elif blockers:
            disposition = "ABSTAINED"
        else:
            disposition = "WINNER" if r is winner else "SUPPRESSED"
        members.append(dict(r, disposition=disposition,
                            canonical=representative["version"] if representative else None))

    reason = "NO_SIGNAL" if enabled else "EXCLUDED"
    if blockers:
        reason = blockers[0]
    elif winner:
        reason = "SIGNAL"
    return dict(side=winner["side"] if winner else None, winner=winner["version"] if winner else None,
                winner_definition=winner["definition"] if winner else None,
                priority=winner["priority"] if winner else None,
                cutoff_ms=next(iter(cutoffs)) if len(cutoffs) == 1 else None,
                reason=reason, blockers=list(dict.fromkeys(blockers)), members=members)


def decide(rows: list[dict]) -> dict:
    """Rank a complete snapshot. Callers must represent every missing required result explicitly.

    Unknown failure codes abstain. Invalid envelopes raise without returning a partial ranking.
    A winner only qualifies for subsequent eligibility and risk checks.
    """
    if type(rows) is not list:
        raise ValueError("Invalid strategy batch")
    groups = defaultdict(dict)
    for row in rows:
        if not _valid(row):
            raise ValueError("Invalid strategy completion")
        # Fixed field order keeps even the serialized report stable under key reordering.
        groups[row["identity"]][_key(row)] = {k: row[k] for k in _FIELDS[1:]}

    decisions = {}
    qualified = []
    for identity in sorted(groups):
        group = groups[identity]
        result = _resolve([group[k] for k in sorted(group)])
        decisions[identity] = result
        if result["winner"] is not None:
            qualified.append((result["cutoff_ms"], result["priority"], identity, result["winner"]))
    return dict(order_authority=False, decisions=decisions, order=[t[2] for t in sorted(qualified)])
