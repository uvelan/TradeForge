"""Qualifying decision handoff to the existing versioned Trade Plan store."""
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import HTTPException

from .schemas import StrategyPlanReference, TradePlan


def thesis_at_decision(case: dict) -> dict:
    """Describe the frozen execution policy using only fields known at qualification."""
    plan = case["plan"]
    stop = f"{plan['stop'] / 100000:.5f}"
    target = f"{plan['target'] / 100000:.5f}"
    short = case["branch"] == "short"
    exit_side = "ask" if short else "bid"
    if case["variant"] == "baseline":
        return {
            "stop_extreme": case["extreme"],
            "invalidation": f"The protective stop is the frozen arm extreme at {stop}. "
                            f"A stop touch on the {exit_side} before a fill invalidates the pending limit.",
            "management": f"Protective stop {stop}. Fixed 2R target {target}. "
                          f"Close an open position at the stop, target or session end on the {exit_side}.",
        }

    extreme = case["sweep"]["extreme"]
    far = case["entry_gap"]["hi" if short else "lo"]
    beyond = "strictly above" if short else "strictly below"
    return {
        "timeframe": "M3", "price_basis": "BID", "close_operator": ">" if short else "<",
        "sweep_extreme": extreme, "far_gap_edge": far,
        "pending": "THESIS_INVALID", "open_position": "THESIS_EXIT",
        "invalidation": f"The {case['branch']} thesis fails when a completed M3 bid candle closes "
                        f"{beyond} either the sweep extreme {extreme / 100000:.5f} or "
                        f"the far gap edge {far / 100000:.5f}. "
                        "A close equal to a level only invalidates if it crossed the other level.",
        "management": f"Buffered protective stop {stop}. Structural target {target} ({plan['planned_R']:.4f}R). "
                      "On a thesis break, cancel the pending limit before a fill or exit the open position "
                      f"on the next executable {exit_side}. For an open position the stop and target take precedence. "
                      "A missing closing minute at an M3 boundary also invalidates the thesis.",
    }


def resolve(reference: StrategyPlanReference) -> dict:
    from .strategy_midnight_runs import resolve_strategy_case

    result = resolve_strategy_case(reference.run_id, reference.case_id, reference.at)
    case = result["case"]
    evidence = {key: result[key] for key in (
        "strategy_id", "version", "version_id", "variant", "symbol", "run_id",
        "replay", "authority", "input_kind", "quote_manifest_sha256",
    )}
    return dict(**evidence, case_id=case["id"], at=case["decision"], day=case["day"],
                direction=case["branch"], price_scale=100000, thesis=thesis_at_decision(case), **case["plan"])


def validate_identity(plan: TradePlan, evidence: dict) -> None:
    # Generic chart captures and SMT records do not bind their source partitions or
    # observation availability to this saved strategy run, even when the times agree.
    if plan.snapshot_id is not None or plan.signal_reference is not None:
        raise HTTPException(422, "The attachment has no verified source and cutoff for this saved Midnight run")
    direction = "BUY" if evidence["direction"] == "long" else "SELL"
    expected_cutoff = datetime.fromtimestamp(evidence["at"], UTC).isoformat().replace("+00:00", "Z")
    if plan.knowledge_cutoff_utc != expected_cutoff:
        raise HTTPException(422, "A strategy-derived plan must retain the decision cutoff")
    if (plan.symbol, plan.direction, plan.timeframe) != (evidence["symbol"], direction, "M3"):
        raise HTTPException(422, "A strategy-derived plan must keep its original pair, direction and timeframe")


def draft(reference: StrategyPlanReference) -> dict:
    source = resolve(reference)
    price = lambda key: Decimal(source[key]) / source["price_scale"]
    variant_name = {"strict": "Owner strict", "baseline": "Chart baseline",
                    "sequential": "Sequential v2", "external": "External v3", "context": "Context First v4"}[source["variant"]]
    size = source.get("size", {})
    cutoff = datetime.fromtimestamp(reference.at, UTC).isoformat().replace("+00:00", "Z")
    plan = TradePlan(
        symbol=source["symbol"], direction="SELL" if source["direction"] == "short" else "BUY",
        strategy=f"Midnight FVG · {variant_name}", session="LONDON", timeframe="M3",
        context=f'{source["symbol"]} · New York session {source["day"]} · {source["input_kind"]}',
        observation=f'Qualified {source["direction"]} case at {cutoff}.',
        evidence=f'Frozen decision {reference.case_id} in saved strategy run {reference.run_id}.',
        hypothesis=f'The {source["direction"]} setup remains valid until its thesis invalidates.',
        setup=f'{variant_name} admission under saved strategy version {source["version"]}.',
        trigger=f'Retest the qualifying M3 gap at {price("entry"):.5f}.',
        invalidation=source["thesis"]["invalidation"],
        management=source["thesis"]["management"],
        entry=price("entry"), stop=price("stop"), target=price("target"),
        equity_usd=size.get("equity", 10000), risk_percent=size.get("risk_pct", 0.5),
        pip_value_per_lot_usd=10, knowledge_cutoff_utc=cutoff, strategy_reference=reference,
    )
    return {"plan": plan.model_dump(mode="json"), "strategy_evidence": source}
