"""Qualifying decision handoff to the existing versioned Trade Plan store."""
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import HTTPException

from .schemas import StrategyPlanReference, TradePlan


def resolve(reference: StrategyPlanReference) -> dict:
    from .strategy_midnight_runs import resolve_strategy_case

    result = resolve_strategy_case(reference.run_id, reference.case_id, reference.at)
    case = result["case"]
    evidence = {key: result[key] for key in (
        "strategy_id", "version", "version_id", "variant", "symbol", "run_id",
        "replay", "authority", "input_kind",
    )}
    return dict(**evidence, case_id=case["id"], at=case["decision"], day=case["day"],
                direction=case["branch"], price_scale=100000, **case["plan"])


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
    strict = source["variant"] == "strict"
    variant_name = "Owner strict" if strict else "Chart baseline"
    size = source.get("size", {})
    cutoff = datetime.fromtimestamp(reference.at, UTC).isoformat().replace("+00:00", "Z")
    plan = TradePlan(
        symbol=source["symbol"], direction="SELL" if source["direction"] == "short" else "BUY",
        strategy=f"Midnight FVG Â· {variant_name}", session="LONDON", timeframe="M3",
        context=f'{source["symbol"]} Â· New York session {source["day"]} Â· {source["input_kind"]}',
        observation=f'Qualified {source["direction"]} case at {cutoff}.',
        evidence=f'Frozen decision {reference.case_id} in saved strategy run {reference.run_id}.',
        hypothesis=f'The {source["direction"]} setup remains valid until its thesis invalidates.',
        setup=f'{variant_name} admission under saved strategy version {source["version"]}.',
        trigger=f'Retest the qualifying M3 gap at {price("entry"):.5f}.',
        invalidation=f'Original protective stop {price("stop"):.5f}.',
        management=f'Original target {price("target"):.5f} ({source["planned_R"]:.4f}R).',
        entry=price("entry"), stop=price("stop"), target=price("target"),
        equity_usd=size.get("equity", 10000), risk_percent=size.get("risk_pct", 0.5),
        pip_value_per_lot_usd=10, knowledge_cutoff_utc=cutoff, strategy_reference=reference,
    )
    return {"plan": plan.model_dump(mode="json"), "strategy_evidence": source}
