"""Deterministic, read-only pre-trade review of a draft and earlier manual results."""

import json
from datetime import UTC, datetime
from decimal import Decimal, DecimalException, localcontext

from fastapi import APIRouter, HTTPException

from . import db, domain, risk, strategy_plan
from .schemas import SignalReference, TradePlan
from .strategy_evidence import fingerprint

router = APIRouter(prefix="/api/risk")


def boundary(conn, plan, issued):
    snapshot = domain.validate_plan_snapshot(conn, plan)
    signal = domain.linked_signal(conn, plan)
    signals = {"plan": signal} if signal else {}
    if snapshot and snapshot[0].get("signal_reference"):
        ref = SignalReference.model_validate(snapshot[0]["signal_reference"])
        signals["chart"] = domain.resolve_signal(conn, ref)
    limit = datetime.fromisoformat(
        domain._export_boundary(issued, plan, snapshot, signals)
    )
    if plan.strategy_reference:
        ref = plan.strategy_reference
        strategy_plan.validate_identity(plan, strategy_plan.resolve(ref))
        limit = min(limit, datetime.fromtimestamp(ref.at, UTC))
    return (
        limit.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    )


def prior(conn, plan, cutoff):
    # Exact symbol, direction, model, session and timeframe. Keyset index bounds
    # the search to the last 500 completed manual outcomes, across all models.
    candidates = conn.execute(
        """
        WITH recent AS MATERIALIZED (
          SELECT trade_id,recorded_at,result_r FROM trade_outcomes t
          WHERE recorded_at < ? AND NOT EXISTS (
            SELECT 1 FROM plan_paper_events e WHERE e.trade_id=t.trade_id)
          ORDER BY recorded_at DESC,trade_id DESC LIMIT 500)
        SELECT o.*,p.version,p.payload FROM recent o JOIN plan_versions p ON
          p.trade_id=o.trade_id AND p.version=(SELECT MAX(version) FROM plan_versions WHERE trade_id=o.trade_id)
        WHERE p.created_at<=o.recorded_at
        ORDER BY o.recorded_at DESC,o.trade_id DESC""",
        (cutoff,),
    )
    matches = []
    for row in candidates:
        record = json.loads(row["payload"])
        if any(
            record.get(k) != getattr(plan, k)
            for k in ("symbol", "direction", "timeframe", "session")
        ):
            continue
        if record["strategy"].strip().casefold() != plan.strategy.strip().casefold():
            continue
        result = Decimal(row["result_r"])
        if not result.is_finite() or abs(result) > 1_000_000:
            raise HTTPException(409, "Invalid historical outcome")
        matches.append(
            {
                "trade_id": row["trade_id"],
                "version": row["version"],
                "recorded": row["recorded_at"],
                "r": str(result),
            }
        )
    return matches


@router.post("/assess")
def assess(plan: TradePlan):
    numbers = [
        plan.entry,
        plan.stop,
        plan.target,
        plan.equity_usd,
        plan.pip_value_per_lot_usd,
        plan.risk_percent,
    ]
    if any(
        len(x.as_tuple().digits) > 24 or not -12 <= x.as_tuple().exponent <= 12
        for x in numbers
    ):
        raise HTTPException(422, "Use up to 24 digits and 12 decimal places")
    with db.transaction() as conn, localcontext() as ctx:
        ctx.prec = 96
        conn.execute("BEGIN")
        cutoff = boundary(conn, plan, db.utc_now())
        try:
            sizing = risk.evaluate(plan)
            history = prior(conn, plan, cutoff)
        except DecimalException as exc:
            raise HTTPException(422, "Check price precision and sizing inputs") from exc
        checks = []

        def check(name, passed, action):
            checks.append({"name": name, "passed": passed, "action": action})

        fields = [
            getattr(plan, k).strip().casefold()
            for k in (
                "context",
                "observation",
                "evidence",
                "hypothesis",
                "setup",
                "trigger",
                "invalidation",
                "management",
            )
        ]
        check(
            "Distinct reasoning",
            len(set(fields)) == len(fields) and all(len(s) >= 5 for s in fields),
            "Separate the observed facts, hypothesis, trigger, invalidation and management rules.",
        )
        check(
            "Evidence link",
            bool(plan.snapshot_id or plan.signal_reference or plan.strategy_reference),
            "Attach a chart, recorded signal or strategy decision for later review.",
        )
        check(
            "Risk grid",
            Decimal(sizing["illustrative_lots"]) >= Decimal("0.01"),
            "Risk budget cannot fund the illustrative minimum lot.",
        )
        check(
            "Gross payoff",
            abs(plan.target - plan.entry) >= abs(plan.stop - plan.entry),
            "Target distance is smaller than stop distance. Review the required win rate and costs.",
        )
        values = [Decimal(item["r"]) for item in history]
        n = len(values)
        mean = round(sum(values) / n, 4) if n >= 3 else None
        feedback = []
        if n < 3:
            feedback.append("Fewer than three prior matches. No average is shown.")
        elif mean <= 0:
            feedback.append(
                "Matched outcomes averaged zero or less. Inspect the loss cases and costs before further simulation."
            )
        if n >= 3 and n < 30:
            feedback.append("Small sample. Compare additional independent sessions.")
        if n >= 3 and all(r < 0 for r in values[:3]):
            feedback.append(
                "Three recent losses in this group. Review whether the written trigger and stop were followed."
            )
        loss = abs(plan.entry - plan.stop)
        gross_break_even = round(100 * loss / (loss + abs(plan.target - plan.entry)), 2)
        report = {
            "model": "PLAN_PROCESS_V1",
            "cutoff": cutoff,
            "plan": fingerprint(plan.model_dump(mode="json")),
            "checks": checks,
            "sizing": sizing,
            "break_even_pct": str(gross_break_even),
            "matches": n,
            "wins": sum(v > 0 for v in values),
            "mean_r": None if mean is None else str(mean),
            "history": history[:10],
            "history_digest": fingerprint(history),
            "feedback": feedback,
            "order_routing": False,
        }
    return {**report, "digest": fingerprint(report)}
