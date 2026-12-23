"""Deterministic historical research review. No data reads or order decisions."""

from typing import Literal, TypedDict

from .contracts import check, digest
from .research_contracts import Decision


class Finding(TypedDict):
    area: Literal["structure", "volume", "company", "news", "macro", "risk"]
    status: Literal["OBSERVED", "UNKNOWN", "BLOCKED", "CONTRARY", "ADVERSE"]
    detail: str
    evidence_ids: list[str]
    measurements: dict


def _company(facts, cutoff, vetoes):
    filing = facts.get("filing")
    frozen = facts.get("cutoff_ms")
    if not filing or type(frozen) is not int or not 0 <= filing["received_ms"] <= frozen <= cutoff:
        vetoes.append("MISSING_FILING")
        return Finding(area="company", status="UNKNOWN", detail="No matching filing at this cutoff.",
                       evidence_ids=[], measurements={})

    values = filing["values"]
    profit = values.get("net_income")
    cash = values.get("operating_cash_flow")
    ids = [filing["id"]]
    measures = {"cutoff_ms": frozen, "net_income_paise": profit, "operating_cash_flow_paise": cash,
                "period": filing["period"], "frequency": filing["frequency"],
                "cash_conversion": None, "prior_cash_conversion": None}
    notes = []
    status = "OBSERVED"
    if profit is None or cash is None:
        status = "UNKNOWN"
        notes.append("Net income or operating cash flow is missing.")
        vetoes.append("INCOMPLETE_CASH_FLOW")
    elif profit > 0 and cash < 0:
        status = "CONTRARY"
        notes.append("Positive earnings conflict with negative operating cash flow.")
        vetoes.append("EARNINGS_CASH_DIVERGENCE")
    if facts.get("adverse_effects") or any((values.get(k) or 0) < 0 for k in ("net_income", "operating_cash_flow")):
        if status != "CONTRARY":
            status = "ADVERSE"
        notes.append("The filing identifies adverse business effects.")
        vetoes.append("ADVERSE_FILING")

    prior = facts.get("prior_filing")
    if prior and prior["received_ms"] <= frozen and all(
        prior[k] == filing[k] for k in ("currency", "unit", "frequency", "scope")
    ):
        old = prior["values"]
        if prior["period"] == filing["period"] and old != values and filing.get("replaces") != prior["id"]:
            ids.append(prior["id"])
            status = "CONTRARY"
            notes.append("Conflicting statements for the same period lack a revision link.")
            vetoes.append("CONFLICTING_FILINGS")
        elif (prior["period"] < filing["period"] and (profit or 0) > 0 and cash is not None
              and (old.get("net_income") or 0) > 0 and old.get("operating_cash_flow") is not None):
            ids.append(prior["id"])
            measures["prior_cash_conversion"] = round(old["operating_cash_flow"] / old["net_income"], 4)
            if cash * old["net_income"] < old["operating_cash_flow"] * profit:
                if status != "CONTRARY":
                    status = "ADVERSE"
                notes.append("Operating cash flow per unit of profit declined.")
                vetoes.append("DECLINING_CASH_CONVERSION")
    if (profit or 0) > 0 and cash is not None:
        measures["cash_conversion"] = round(cash / profit, 4)
    if measures["prior_cash_conversion"] is None:
        notes.append("Cash conversion trend is unknown without comparable profitable periods.")
    return Finding(area="company", status=status, detail=" ".join(notes) or "Cash conversion did not decline.",
                   evidence_ids=ids, measurements=measures)


def _news(scope, area):
    # Titles, URLs and free-form content are untrusted and cannot affect a veto.
    ids = [item["id"] for item in scope.get("items", [])]
    return Finding(area=area, status="OBSERVED" if ids else "UNKNOWN",
                   detail="Headlines are context only." if ids else "No eligible headlines supplied.",
                   evidence_ids=ids, measurements={"count": len(ids), "omitted": scope.get("omitted")})


def review(decision: dict, feed: dict, fundamentals: dict | None, headlines: dict) -> dict:
    """Review a replay result with receipts frozen by the decision cutoff, never interpreting publisher text.

    A caller may supply a prior_filing from the same issuer alongside the current
    filing. Missing historical comparisons and headline coverage remain unknown.
    """
    base = Decision.model_validate({k: decision[k] for k in Decision.model_fields})
    signal = decision["signal"]
    check(decision["id"] == base.fingerprint() and digest(signal) == base.feature_digest,
          "Decision or measured features changed", 409)
    signal = signal or {}
    vetoes = [base.reason] if base.reason else []
    ids = [decision["id"], base.feature_digest]
    structure = Finding(
        area="structure", status="UNKNOWN" if not signal else "OBSERVED" if base.side else "BLOCKED",
        detail=("A return inside the prior range invalidates the breakout." if base.side
                else "Close stayed inside the prior range." if signal else "Incomplete price window."),
        evidence_ids=ids, measurements={k: signal.get(k) for k in ("side", "close", "range_bp", "break_bp")},
    )
    ratio, capacity = signal.get("volume_ratio"), signal.get("capacity")
    weak = ratio is None or ratio < 1.2
    constrained = capacity is None or capacity < 1
    if weak:
        vetoes.append("WEAK_VOLUME" if ratio is not None else "UNKNOWN_VOLUME")
    if constrained:
        vetoes.append("PARTICIPATION_LIMIT" if capacity is not None else "UNKNOWN_CAPACITY")
    volume = Finding(
        area="volume", status="UNKNOWN" if ratio is None or capacity is None else
        "BLOCKED" if weak or constrained else "OBSERVED",
        detail="The historical screen requires relative volume of 1.2 and capacity of at least one share.",
        evidence_ids=ids, measurements={"volume_ratio": ratio, "capacity": capacity},
    )
    blocked = feed.get("blockers") or []
    if not feed.get("id") or feed.get("eligible") is not True or blocked:
        vetoes.append("FEED_INELIGIBLE")
    company = _company(fundamentals or {}, base.cutoff_ms, vetoes)
    vetoes = list(dict.fromkeys(vetoes))
    risk = Finding(
        area="risk", status="BLOCKED" if vetoes else "OBSERVED",
        detail="One or more checks failed." if vetoes else "Historical screen only. Arrival and fills are unverified.",
        evidence_ids=[feed["id"]] if feed.get("id") else [],
        measurements={"feed_eligible": feed.get("eligible"), "blockers": list(blocked)},
    )
    return {
        "decision_id": decision["id"], "cutoff_ms": base.cutoff_ms, "side": base.side,
        "findings": [structure, volume, company, _news(headlines.get(base.symbol, {}), "news"),
                     _news(headlines.get("*", {}), "macro"), risk],
        "vetoes": vetoes, "disposition": "ABSTAIN" if vetoes else "RESEARCH_ONLY",
        "order_authority": False, "promotion": "BLOCKED",
    }
