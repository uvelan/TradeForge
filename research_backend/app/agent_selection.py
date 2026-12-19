"""Deterministic, shadow-only selection over a caller-verified M1 snapshot.

The caller authenticates the registry, issuer/group bindings, model, evidence
and lower-bound scores. Quality includes the liquidity screen. This function
does not price trades, manage existing positions, change locks or authorize
orders. A row's score is a lower bound on net advantage over no action in
basis points of risk. The no-action score is zero.
"""
from collections import Counter, defaultdict
from itertools import groupby
import re

from .markets.contracts import valid_symbol

POLICY = "M1_SHADOW_SELECTION_V1"
_SIGNAL = ("identity","version","definition","parent","side","cutoff_ms","at_ms","score_bps","reason","evidence")
_METADATA = ("symbol","venue","issuer","group","quality","locked","review_ms")
_DIGEST = re.compile("[0-9a-f]{64}")
_CODE = re.compile("[A-Z][A-Z0-9_]{0,63}")
_BINDING = re.compile("[A-Za-z0-9._:-]{1,96}")
MAX = 2**53 - 1


def _check(ok):
    if not ok:
        raise ValueError("Invalid shadow selection snapshot")


def _integer(value, low=0, high=MAX):
    return type(value) is int and low <= value <= high


def _matches(value, rule):
    return type(value) is str and rule.fullmatch(value)


def _scope(items, fields):
    _check(type(items) is list and len(items) <= 4)
    result = {}
    for item in items:
        _check(type(item) is dict and item.keys() == fields
               and _matches(item["identity"], _DIGEST) and item["identity"] not in result
               and all(_matches(item[k], _BINDING) for k in ("issuer","group")))
        result[item["identity"]] = item
    return result


def _exposures(item):
    return (("issuer",item["issuer"].upper()), ("group",item["group"].upper()))


def _snapshot(universe, occupied):
    instruments = _scope(universe, {"identity", *_METADATA})
    holdings = _scope(occupied, {"identity","issuer","group"})
    symbols = set()
    for identity, item in instruments.items():
        venue, symbol = item["venue"], item["symbol"]
        _check(venue in ("FX","NSE","BSE") and type(symbol) is str and valid_symbol(venue,symbol)
               and (venue,symbol) not in symbols and _integer(item["quality"],0,10000)
               and type(item["locked"]) is bool and _integer(item["review_ms"]))
        symbols.add((venue,symbol))
        if identity in holdings:
            _check(_exposures(holdings[identity]) == _exposures(item))
    return instruments, holdings


def _decision(raw, instruments, holdings, occupied, at):
    _check(type(raw) is dict and raw.keys() == set(_SIGNAL)
           and all(_matches(raw[k],_DIGEST) for k in ("identity","definition","parent","evidence"))
           and all(_matches(raw[k],_CODE) for k in ("version","reason"))
           and raw["side"] in ("BUY","SELL") and _integer(raw["at_ms"]) and _integer(raw["cutoff_ms"])
           and (raw["score_bps"] is None or _integer(raw["score_bps"],-MAX)))
    key = raw["identity"]
    item = instruments.get(key,{})
    row = {k:raw[k] for k in _SIGNAL}
    row.update({k:item.get(k) for k in _METADATA})
    if not item:
        code = "UNKNOWN_INSTRUMENT"
    elif key in holdings:
        code = "OCCUPIED"
    elif item["locked"]:
        code = "LOCKED"
    elif item["review_ms"] > at:
        code = "REVIEW_NOT_DUE"
    elif item["quality"] == 0:
        code = "INSUFFICIENT_QUALITY"
    elif _exposures(item)[0] in occupied:
        code = "ISSUER_OCCUPIED"
    elif _exposures(item)[1] in occupied:
        code = "GROUP_OCCUPIED"
    elif raw["at_ms"] != at:
        code = "STALE_SCORE" if raw["at_ms"] < at else "FUTURE_SCORE"
    elif raw["cutoff_ms"] > at:
        code = "FUTURE_CUTOFF"
    elif at - raw["cutoff_ms"] >= 60000:
        code = "STALE_CUTOFF"
    elif raw["reason"] != "QUALIFIED":
        code = "INELIGIBLE"
    elif raw["score_bps"] is None:
        code = "MISSING_SCORE"
    elif raw["score_bps"] <= 0:
        code = "NO_ADVANTAGE"
    else:
        code = None
    row["disposition"] = code
    return row


def _stable(row):
    # Fixed field order, including conflicting completions. Never compare None to an integer.
    return tuple((row[k] is not None, row[k]) for k in _SIGNAL)


def _consistent(batch):
    # Check all same-cut completions, including a failed evaluation sharing
    # the version or definition of a passing one. Never keep just the pass.
    versions, definitions = {}, {}
    for row in batch:
        versions.setdefault(row["version"],set()).add(_stable(row))
        definitions.setdefault(row["definition"],set()).add(
            (row["parent"],row["side"],row["score_bps"],row["cutoff_ms"],row["reason"]))
    issue = None
    if len({row["cutoff_ms"] for row in batch}) > 1:
        issue = "CUTOFF_MISMATCH"
    elif len({row["parent"] for row in batch}) > 1:
        issue = "PARENT_MISMATCH"
    elif any(len(choices)>1 for choices in (*versions.values(), *definitions.values())):
        issue = "DUPLICATE_CONFLICT"
    if issue:
        for row in batch:
            row["disposition"] = issue
    return not issue


def _nominate(batch, directions):
    """Compare only alternatives on one instrument. Copies never increase conviction."""
    if any(len(directions[k]) > 1 for r in batch for k in _resources(r) if k[0] != "group"):
        for row in batch:
            row["disposition"] = "DIRECTION_CONFLICT"
        return None

    # On a buy/buy or sell/sell score tie use the immutable definition, not
    # a caller-chosen label. Version only distinguishes equivalent aliases.
    winner = min(batch,key=lambda r:(-r["score_bps"],r["definition"],r["version"]))
    for row in batch:
        if row is winner:
            continue
        if row["definition"] == winner["definition"]:
            row["disposition"] = "DUPLICATE_DEFINITION"
        elif row["score_bps"] == winner["score_bps"]:
            row["disposition"] = "DEFINITION_TIEBREAK"
        else:
            row["disposition"] = "LOWER_SCORE"
    return winner


def _resources(row):
    return (("parent",row["parent"]), *_exposures(row))


def _rank(row):
    return -row["quality"], -row["score_bps"]


def _allocate(nominees, slots):
    # Lexical identity is for stable rendering only. Never use it to settle
    # economic competition for a shared exposure or the last available slot.
    nominees.sort(key=lambda r:(_rank(r),r["identity"]))
    used, unresolved = set(), set()
    selected = []
    for _, tier in groupby(nominees,key=_rank):
        candidates = []
        for row in tier:
            resources = _resources(row)
            conflict = next((kind for kind,key in resources if (kind,key) in used),None)
            if conflict:
                row["disposition"] = conflict.upper()+"_LIMIT"
            elif unresolved.intersection(resources):
                row["disposition"] = "EXPOSURE_TIE"
            elif len(selected) == slots:
                row["disposition"] = "CAPACITY"
            else:
                candidates.append(row)
        counts = Counter(k for row in candidates for k in _resources(row))
        clear = []
        for row in candidates:
            keys = _resources(row)
            if any(counts[k]>1 for k in keys):
                unresolved.update(keys)
                row["disposition"] = "EXPOSURE_TIE"
            else:
                clear.append(row)
        if len(selected)+len(clear) > slots:
            for row in clear:
                row["disposition"] = "CAPACITY_TIE"
            # Do not bypass an unresolved boundary with a lower-ranked choice.
            slots = len(selected)
        else:
            for row in clear:
                row["disposition"] = "SELECTED"
                used.update(_resources(row))
                selected.append(dict(row))
    return selected


def select(rows, *, at_ms, universe, occupied, max_slots=4):
    """Preserve occupied slots and compare at most 128 pre-evaluated signals.

    Unknown identities cannot participate. Symbol validity is structural for
    Indian equities, where the supplied dated universe is the membership list.
    Every input row is retained in a stable order, including rejected aliases.
    """
    _check(type(rows) is list and len(rows)<=128 and _integer(at_ms) and _integer(max_slots,0,4))
    instruments, holdings = _snapshot(universe,occupied)
    reserved = {e for item in holdings.values() for e in _exposures(item)}
    decisions = sorted((_decision(r,instruments,holdings,reserved,at_ms) for r in rows),key=_stable)
    groups, directions = defaultdict(list), defaultdict(set)
    for row in decisions:
        if row["disposition"] in (None,"INELIGIBLE","MISSING_SCORE","NO_ADVANTAGE"):
            groups[row["identity"]].append(row)
        if row["disposition"] is None:
            for key in _resources(row):
                directions[key].add(row["side"])
    nominees = []
    for batch in groups.values():
        if _consistent(batch):
            eligible = [r for r in batch if r["disposition"] is None]
            if eligible and (winner := _nominate(eligible,directions)):
                nominees.append(winner)
    slots = max(0,max_slots-len(holdings))
    selected = _allocate(nominees,slots)
    reason = ("SELECTED" if selected else "NO_CANDIDATES" if not decisions else
              "CAPACITY" if not slots else "ABSTAIN")
    return dict(order_authority=False, mode="SHADOW", policy=POLICY, at_ms=at_ms,
                max_slots=max_slots, occupied=len(holdings), remaining=slots-len(selected),
                reason=reason, selected=selected, decisions=decisions)
