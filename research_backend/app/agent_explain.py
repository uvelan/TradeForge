"""Read-only explanations of verified public ranking receipts. No model or tool invocation.

The caller supplies agent_rank.public from an authenticated replay, never a document
or a model's proposed report. Private history is absent from this projection. Check
cross-references and arithmetic here, leaving authentication to the receipt reader.
"""

from collections import Counter
import json
import re

from . import agent_score, agent_selection
from .markets.contracts import digest


_HEX = re.compile("[0-9a-f]{64}")
_CLAIM = re.compile("[A-Z][A-Z0-9_]{0,31}")
_RULE = re.compile("(FX_GAP_V1|CASH_TREND_V1)(_SPREAD)?(_MOVE)?(_PEER)?")
_PROBE = re.compile("(FX_GAP_V1|CASH_TREND_V1)_(VOLUME|M5|OPPOSITE|COPY)")
_PAPER = {
    "RESERVED": "reserved paper capacity for a possible entry. A fill still needs an eligible quote",
    "REJECTED": "rejected the paper request", "BLOCKED": "blocked a paper entry",
    "OPEN": "recorded a paper entry fill", "REDUCED": "reduced an existing position",
    "CLOSED": "closed a position", "HOLD": "kept a position open", "WAIT_BAR": "waited for a completed bar",
    "WAIT_QUOTE": "waited for a quote", "NO_SIGNAL": "found no setup", "WAITING": "waited for evidence",
    "UNPRICED": "could not value a position", "EXIT_WAIT": "kept an exit pending",
    "CANCELLED": "cancelled a pending order", "EXPIRED": "let a pending order expire",
}
_REASONS = {
    "INSUFFICIENT_EVIDENCE": "too few resolved opportunities", "INSUFFICIENT_SESSIONS": "too few sessions",
    "TOO_MANY_UNKNOWN": "too many unresolved outcomes", "NO_ADVANTAGE": "insufficient advantage over waiting",
    "DUPLICATE_PARENT": "repeated opportunities", "NOT_HISTORICAL": "invalid publication timing",
    "OUTSIDE_WINDOW": "no usable entry window", "RULE_CHANGED": "the rule version changed",
    "STALE_SCORE": "the score is stale", "INELIGIBLE": "the trial did not qualify",
    "OCCUPIED": "the instrument already has a position or reservation", "LOCKED": "the instrument is locked",
    "REVIEW_NOT_DUE": "the next review is not due", "INSUFFICIENT_QUALITY": "market quality was insufficient",
    "ISSUER_OCCUPIED": "the issuer is already represented", "GROUP_OCCUPIED": "the exposure group is occupied",
    "PARENT_LIMIT": "the same opportunity was already selected", "ISSUER_LIMIT": "another listing took the issuer slot",
    "GROUP_LIMIT": "another instrument took the shared exposure slot", "CAPACITY": "no free slot remained",
    "EXPOSURE_TIE": "the exposure ranking was tied", "CAPACITY_TIE": "the final slot was tied",
    "DIRECTION_CONFLICT": "opposing signals shared the same exposure", "DUPLICATE_CONFLICT": "copies disagreed",
    "DUPLICATE_DEFINITION": "the same rule appeared twice", "DEFINITION_TIEBREAK": "a stable rule ID broke a tie",
    "LOWER_SCORE": "another rule scored higher", "CUTOFF_MISMATCH": "observation cutoffs differed",
    "PARENT_MISMATCH": "opportunities differed", "PEER_MISSING": "the comparison instrument was missing",
    "PEER_UNAVAILABLE": "comparison data was unavailable", "PEER_MISALIGNED": "comparison times differed",
    "PEER_INCOMPATIBLE": "the comparison was incompatible", "UNSUPPORTED_COMPONENT": "unavailable trade volume",
    "UNSUPPORTED_FRAME": "an unsupported timeframe", "CONTRADICTORY_DIRECTIONS": "contradictory directions",
    "NO_SIGNAL": "no setup", "SPREAD_FILTER": "the spread was too wide", "MOVE_FILTER": "too little movement",
    "PEER_FILTER": "the peer did not confirm", "NOT_READY": "the bars were not ready",
    "FEATURE_MISMATCH": "inconsistent features", "INVALID_SPREAD": "invalid spread",
    "INVALID_CUT": "invalid observation window", "ABSTAIN": "the no-action comparison",
}
_PAPER_REASON = {
    "MOVE_FILTER": "the movement fell below the active paper threshold",
    "FILTER_EVIDENCE_UNAVAILABLE": "the active filter evidence could not be verified",
    "WIN_TARGET_REACHED": "the daily win target was reached", "ATTEMPT_LIMIT": "the attempt limit was reached",
    "LOSS_LIMIT": "the loss limit was reached", "CAPITAL_LIMIT": "insufficient available capital",
    "AFTER_COST_RR": "the reward after costs was too low", "RISK_LIMIT": "the risk budget was exhausted",
    "DAILY_LOSS_LIMIT": "the daily loss limit was reached", "DRAWDOWN_LIMIT": "the drawdown limit was reached",
    "ORDER_RISK_LIMIT": "the proposed loss exceeded the order limit", "POSITION_LIMIT": "no position slot was free",
    "UNSETTLED_BALANCE": "a balance was unsettled", "ENTRY_CUTOFF": "the entry window had ended",
    "ISSUER_LIMIT": "the issuer exposure limit was reached", "RETRY_COOLDOWN": "the retry delay was still active",
    "PAUSED": "paper entries were paused", "ISSUER_LOCK": "another listing of the issuer was locked",
    "FLATTEN": "the paper emergency stop was active", "EXPIRED": "the entry window had expired",
}


def _require(ok):
    if not ok:
        raise ValueError("Unverified explanation evidence")


def _shape(value, fields):
    _require(type(value) is dict and value.keys() == set(fields.split()))


def _matches(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value)


def _int(value, low=0, high=2**53-1):
    return type(value) is int and low <= value <= high


def _metric(m, row, at):
    _require(type(m) is dict and m.keys() == agent_score.score([], at_ms=at).keys() | {"trial", "latest_ms"})
    _require(m["policy"] == agent_score.POLICY and _matches(m["trial"], _HEX)
             and m["order_authority"] is False and m["promotion_authority"] is False)
    for key, value in m.items():
        if key not in ("reason", "policy", "trial", "order_authority", "promotion_authority"):
            _require(value is None or _int(value, -(2**53-1)))
    _require((m["min_resolved"], m["min_sessions"], m["max_unknown_bps"], m["min_advantage_bps"]) ==
             (agent_score.MIN_RESOLVED, agent_score.MIN_SESSIONS, agent_score.MAX_UNKNOWN_BPS,
              agent_score.MIN_ADVANTAGE_BPS))
    n, groups = m["resolved"], m["sessions"]
    _require(all(_int(m[k], 0, agent_score.MAX_POINTS)
                 for k in ("submitted", "purged", "resolved", "sessions", "traded", "unknown")))
    _require(groups <= n and m["traded"] <= n and m["latest_ms"] == m["latest_deadline_ms"])
    retained = n+m["unknown"]
    if m["reason"] not in ("DUPLICATE_PARENT", "NOT_HISTORICAL"):
        _require(retained+m["purged"] == m["submitted"] and
                 m["unknown_bps"] == ((m["unknown"]*10000+retained-1)//retained if retained else None))
    if n:
        _require(groups and _int(m["latest_decision_ms"]) and _int(m["latest_ms"])
                 and m["latest_decision_ms"] <= m["latest_ms"] < at)
        _require(_int(m["expectancy_bps"], -agent_score.MAX_BPS, agent_score.MAX_BPS)
                 and _int(m["baseline_bps"], -agent_score.MAX_BPS, agent_score.MAX_BPS)
                 and _int(m["drawdown_bps"]) and m["drawdown_penalty_bps"] == (m["drawdown_bps"]+n-1)//n
                 and m["turnover_penalty_bps"] == (m["traded"]*agent_score.TURNOVER_COST_BPS+n-1)//n)
    if groups >= 2:
        _require(_int(m["uncertainty_bps"]) and m["lower_bps"] == m["expectancy_bps"]-m["uncertainty_bps"])
    reason = m["reason"]
    if reason in ("QUALIFIED", "NO_ADVANTAGE"):
        _require(n >= m["min_resolved"] and groups >= m["min_sessions"]
                 and m["unknown"]*10000 <= (n+m["unknown"])*m["max_unknown_bps"]
                 and m["score_bps"] == m["lower_bps"]-m["drawdown_penalty_bps"]-m["turnover_penalty_bps"]
                 and (reason == "QUALIFIED") == (m["score_bps"] >= m["min_advantage_bps"]))
    else:
        _require(reason in ("TOO_MANY_UNKNOWN", "INSUFFICIENT_EVIDENCE", "INSUFFICIENT_SESSIONS",
                            "DUPLICATE_PARENT", "NOT_HISTORICAL") and m["score_bps"] is None)
    _require((row["reason"] == reason or row["reason"] in ("STALE_SCORE", "OUTSIDE_WINDOW", "RULE_CHANGED"))
             and row["score_bps"] == (m["score_bps"] if row["reason"] == "QUALIFIED" else None))


def _check(report):
    _shape(report, "mode order_authority matched at_ms implementation verdict sources alternatives metrics")
    at, v, sources = report["at_ms"], report["verdict"], report["sources"]
    _require(report["mode"] in ("SYNTHETIC", "SHADOW") and report["order_authority"] is False
             and report["matched"] is True and _matches(report["implementation"], _HEX) and _int(at))
    _shape(v, "mode order_authority policy at_ms max_slots occupied remaining reason selected decisions")
    _require(v["mode"] == "SHADOW" and v["order_authority"] is False and v["policy"] == agent_selection.POLICY
             and _int(v["at_ms"]) and v["at_ms"] == at)
    _require(all(type(rows) is list and len(rows) <= limit for rows, limit in
                 ((sources, 4), (v["selected"], 4), (v["decisions"], 128), (report["alternatives"], 128))))
    _require(sources and type(report["metrics"]) is dict and len(report["metrics"]) == len(v["decisions"]))
    _require(all(_int(v[k], 0, 4) for k in ("max_slots", "occupied", "remaining")))
    slots = max(0, v["max_slots"]-v["occupied"])
    _require(v["remaining"] == slots-len(v["selected"]))
    reason = ("SELECTED" if v["selected"] else "NO_CANDIDATES" if not v["decisions"] else
              "CAPACITY" if slots == 0 else "ABSTAIN")
    _require(v["reason"] == reason)
    index = {}
    for source in sources:
        _shape(source, "identity symbol input parent source original reason")
        _require(all(_matches(source[k], _HEX) for k in ("identity", "input", "parent", "source"))
                 and source["identity"] not in index and source["source"] == sources[0]["source"]
                 and _matches(source["symbol"], r"[A-Z0-9][A-Z0-9&.-]{0,19}") and source["original"] in _PAPER
                 and (source["reason"] is None or _matches(source["reason"], "[A-Z][A-Z0-9_]{0,63}")))
        index[source["identity"]] = source
    proofs, selected, venues = set(), {}, {}
    for row in v["decisions"]:
        _shape(row, "identity symbol venue issuer group version definition parent side cutoff_ms at_ms score_bps "
                    "reason evidence quality locked review_ms disposition")
        src = index.get(row["identity"])
        proof = row["evidence"]
        _require(src and src["symbol"] == row["symbol"] and src["parent"] == row["parent"]
                 and _matches(proof, _HEX) and proof not in proofs and _matches(row["definition"], _HEX)
                 and _matches(row["version"], _RULE) and row["venue"] in ("FX", "NSE", "BSE")
                 and (row["venue"] == "FX") == row["version"].startswith("FX_")
                 and row["side"] in ("BUY", "SELL") and (row["venue"] == "FX" or row["side"] == "BUY")
                 and row["locked"] is (src["original"] != "RESERVED")
                 and _int(row["quality"], 0, 10000) and _int(row["review_ms"])
                 and _int(row["at_ms"]) and row["at_ms"] == at and _int(row["cutoff_ms"])
                 and row["cutoff_ms"] == at-at%60000
                 and all(_matches(row[k], r"[A-Za-z0-9._:-]{1,96}") for k in ("issuer", "group")))
        proofs.add(proof)
        _require(venues.setdefault(row["identity"], row["venue"]) == row["venue"])
        _metric(report["metrics"][proof], row, at)
        if row["disposition"] == "SELECTED":
            _require(row["reason"] == "QUALIFIED" and not row["locked"] and row["quality"] > 0
                     and row["review_ms"] <= at and row["identity"] not in selected)
            selected[row["identity"]] = row
        else:
            _require(row["disposition"] in _REASONS)
    _require(len(v["selected"]) == len(selected))
    for row in v["selected"]:
        _require(type(row) is dict and row == selected.pop(row["identity"]))
    for row in report["alternatives"]:
        _shape(row, "symbol version reason")
        _require(any(s["symbol"] == row["symbol"] for s in sources) and row["reason"] in _REASONS
                 and (row["version"] == "NO_ACTION" or _matches(row["version"], _RULE)
                      or _matches(row["version"], _PROBE)))


def _score_text(m):
    text = (f"{m['resolved']} paired outcomes across {m['sessions']} sessions. "
            f"{m['unknown']} unresolved and {m['purged']} overlapping windows were excluded.")
    if m["resolved"]:
        text += (f" Average net result {m['expectancy_bps']:,} bps of risk. "
                 f"The fixed baseline averaged {m['baseline_bps']:,} bps.")
    if m["score_bps"] is not None:
        text += (f" Subtract {m['uncertainty_bps']:,} for session uncertainty, "
                 f"{m['drawdown_penalty_bps']:,} for drawdown and {m['turnover_penalty_bps']:,} for turnover. "
                 f"The score is {m['score_bps']:,} bps above the zero-action reference."
                 if m["score_bps"] > 0 else
                 f" After uncertainty, drawdown and turnover, the score is {m['score_bps']:,} bps.")
    return text


def _reason(row):
    return _REASONS[row["reason"] if row["disposition"] == "INELIGIBLE" else row["disposition"]]


def _claims(report):
    claims = []
    v, metrics = report["verdict"], report["metrics"]
    rows, picks = v["decisions"], v["selected"]
    receipt = report["sources"][0]["source"]

    def add(code, text, *refs):
        claims.append(dict(id=code, text=text, citations=list(dict.fromkeys(refs))))

    copies = Counter(s["symbol"] for s in report["sources"])
    def listing(row):
        if copies[row["symbol"]] == 1:
            return row["symbol"]
        suffix = row.get("venue") or "input "+row["input"][:12]
        return f"{row['symbol']} ({suffix})"

    conclusion = {"SELECTED": "Selected "+", ".join(listing(r) for r in picks)+" for shadow review.",
                  "NO_CANDIDATES": "No rule produced a signal. The review abstained.",
                  "CAPACITY": "No slot was available. The review abstained.",
                  "ABSTAIN": "The review abstained. No candidate cleared every check."}
    label = "Synthetic example" if report["mode"] == "SYNTHETIC" else "Shadow comparison"
    add("DECISION", f"{label}. {conclusion[v['reason']]} The ranking cannot change paper positions or submit orders.",
        *([r["evidence"] for r in picks] or [receipt]))
    add("LIMITS", f"The review allowed {v['max_slots']} slots. {v['occupied']} were occupied and "
        f"{v['remaining']} remained after selection. Eligible instruments compete on market quality first, "
        "then score. An unresolved exposure tie blocks selection.", receipt, report["implementation"])
    add("EVIDENCE", "One risk unit equals 10,000 basis points (bps). Scoring requires at least 100 resolved "
        "pairs across 30 sessions, at most 10% unknowns and a score of at least 100 bps over waiting. "
        "This research comparison cannot promote a strategy.", report["implementation"])
    for i, source in enumerate(sorted(report["sources"], key=lambda s: s["identity"]), 1):
        batch = [r for r in rows if r["identity"] == source["identity"]]
        symbol = listing(batch[0] if batch else source)
        action = _PAPER[source["original"]]
        detail = _PAPER_REASON.get(source["reason"])
        add(f"PAPER_{i}", f"{symbol}. The original paper worker {action}."
            + (f" Recorded reason — {detail}." if detail else ""), receipt, source["input"])
        if not batch:
            continue
        # Focus on the selected rule, or the leading blocked nomination. Never
        # select a new winner or turn a lower-ranked alternative into a pick.
        focus = min(batch, key=lambda r: (r["disposition"] != "SELECTED",
                   r["disposition"] in ("DEFINITION_TIEBREAK", "LOWER_SCORE", "DUPLICATE_DEFINITION"),
                   -(r["score_bps"] or 0), r["definition"], r["version"]))
        selected = focus["disposition"] == "SELECTED"
        family = "FX gap" if focus["venue"] == "FX" else "cash trend"
        filters = [phrase for key, phrase in (("_SPREAD", "spread"), ("_MOVE", "movement size"),
                   ("_PEER", "peer direction")) if key in focus["version"]]
        rule = family+" with "+", ".join(filters) if filters else family
        result = "Selected for comparison" if selected else "Skipped because "+_reason(focus)
        add(("PICK_" if selected else "WAIT_")+str(i),
            f"{symbol} · {focus['version']}. The {rule} rule produced a {focus['side'].lower()} signal. "
            f"Market quality was {focus['quality']:,} out of 10,000. {result}.",
            focus["evidence"], source["input"])
        add(f"SCORE_{i}", f"{symbol} · {focus['version']}. "+_score_text(metrics[focus["evidence"]]),
            focus["evidence"])
        others = [r for r in batch if r is not focus]
        if others:
            details = " ".join(f"{r['version']} — {_reason(r)}." for r in others)
            add(f"OTHER_{i}", f"{symbol} alternatives. {details}", *(r["evidence"] for r in others))
    for i, symbol in enumerate(sorted({row["symbol"] for row in report["alternatives"]}), 1):
        reasons = Counter(row["reason"] for row in report["alternatives"] if row["symbol"] == symbol)
        details = " ".join(f"{reasons[key]} × {_REASONS[key]}." for key in sorted(reasons))
        scope = symbol if copies[symbol] == 1 else f"{symbol} across {copies[symbol]} listings combined"
        add(f"CHECKS_{i}", f"{scope} trials outside the ranking. {details}",
            *(r["input"] for r in report["sources"] if r["symbol"] == symbol))
    return claims


def build(report: dict) -> dict:
    """Explain an already authenticated public replay. No user or model prose is rendered."""
    try:
        _check(report)
        body = dict(mode=report["mode"], order_authority=False, promotion_authority=False,
                    at_ms=report["at_ms"], claims=_claims(report), source_digest=digest(report))
        return dict(body, digest=digest(body))
    except (KeyError, TypeError, ValueError, ArithmeticError, RecursionError):
        raise ValueError("Unverified explanation evidence") from None


def schema(target: dict | None = None) -> dict:
    """Only identifiers are accepted. The server chooses the target from a fresh build."""
    fields = {"claim_id": dict(type="string", pattern="^[A-Z][A-Z0-9_]{0,31}$"),
              "citation": dict(type="string", pattern="^[a-f0-9]{64}$")}
    if target is not None:
        _shape(target, "id text citations")
        refs = target["citations"]
        _require(_matches(target["id"], _CLAIM) and type(refs) is list and 1 <= len(refs) <= 128
                 and all(_matches(ref, _HEX) for ref in refs))
        fields["claim_id"]["enum"] = [target["id"]]
        fields["citation"]["enum"] = list(refs)
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


def _unique(pairs):
    _require(len(pairs) == len(dict(pairs)))
    return dict(pairs)


def validate(raw: str, target: dict) -> dict:
    """Validate an untrusted raw response against a server-owned claim, never model-supplied evidence."""
    try:
        _require(type(raw) is str and 0 < len(raw) <= 512 and raw.isascii())
        fields = schema(target)["properties"]
        result = json.loads(raw, object_pairs_hook=_unique)
        _shape(result, "claim_id citation")
        _require(all(type(result[k]) is str and result[k] in field["enum"] for k, field in fields.items()))
        return dict(claim_id=result["claim_id"], citation=result["citation"])
    except (KeyError, TypeError, ValueError, RecursionError):
        raise ValueError("Unverified model reference") from None
