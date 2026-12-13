"""Two-step research plans and mutually exclusive journal decisions."""

import json
from datetime import UTC, datetime
from decimal import Decimal, DecimalException
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import db, domain, risk
from .analysis_evidence import canonical
from .automation_source import POLICY, validate
from .schemas import JournalInput, TradePlan
from .strategy_evidence import fingerprint

router = APIRouter(prefix="/decisions")
PAPER = "Recording simulation has no verified BI5 quotes. Paper actions unavailable."


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    equity_usd: Decimal = Field(gt=0, le=10**11, decimal_places=2)
    pip_value_per_lot_usd: Decimal = Field(gt=0, le=10**6, decimal_places=8)
    open_risk_pct: Decimal = Field(ge=0, le=100, decimal_places=6)
    session_loss_pct: Decimal = Field(ge=0, le=100, decimal_places=6)
    hypothesis: str = Field(min_length=5, max_length=2000)


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["PLAN", "PASS"]
    note: str = Field(min_length=3, max_length=2000)
    inputs: Inputs | None = None
    draft_id: str | None = None


def proof(conn, key):
    row = conn.execute(
        """SELECT d.*,v.definition,v.status,v.configuration_fingerprint,v.version
                          FROM automation_decisions d JOIN strategy_versions v USING(version_id)
                          WHERE d.id=?""",
        (key,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Unknown recording decision")
    trace = json.loads(row["payload"])
    if (
        fingerprint(trace) != key
        or row["configuration_fingerprint"] != trace["fingerprint"]
        or any(
            row[k] != trace[k]
            for k in (
                "state",
                "recording_id",
                "version_id",
                "feed_id",
                "position",
                "attempt",
                "end_ms",
                "closed_ms",
                "committed_ms",
            )
        )
    ):
        raise HTTPException(409, "Recording evidence mismatch")
    return dict(row, definition=json.loads(row["definition"])), trace


def saved(conn, key):
    row = conn.execute("SELECT * FROM automation_resolutions WHERE decision_id=?", (key,)).fetchone()
    if row:
        return dict(row, payload=json.loads(row["payload"]))


@router.get("/{key}")
def decision(key: str):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        row, trace = proof(conn, key)
        return {
            "id": key,
            "trace": trace,
            "definition": row["definition"],
            "version": row["version"],
            "resolution": saved(conn, key),
            "paper_block": PAPER,
        }


def prepare(conn, key, inputs):
    row, trace = proof(conn, key)
    if (
        trace["policy"] != POLICY
        or trace["state"] != "TRIGGER_QUALIFIED"
        or not trace["entry_intent"]
        or trace["trigger_activated_at"] * 1000 != row["closed_ms"]
    ):
        raise HTTPException(409, "Requires a qualified trigger at this close")
    try:
        strategy = validate(row, trace["london_enabled"])
        intent, management, limits = strategy.trade_intent, strategy.management, strategy.risk
        symbol = trace["entry_intent"]["symbol"]
        if symbol not in ("EURUSD", "GBPUSD") or trace["entry_intent"]["price_basis"] != "BID":
            raise ValueError("Requires EURUSD or GBPUSD BID")
        cap = next(
            (item.max_risk_percent for item in limits.instrument_limits if item.role == intent.role), None
        )
        if not all(
            (
                cap,
                limits.account_risk_pct,
                limits.max_simultaneous_exposure_pct,
                limits.max_session_loss_pct,
                limits.min_reward_risk,
                management.initial_stop,
                management.target,
            )
        ):
            raise ValueError("Missing stop, target or risk policy")
        pct = Decimal(str(limits.account_risk_pct))
        exposure = inputs.open_risk_pct + pct
        if (
            pct > Decimal(str(cap))
            or exposure > Decimal(str(limits.max_simultaneous_exposure_pct))
            or exposure + inputs.session_loss_pct > Decimal(str(limits.max_session_loss_pct))
        ):
            raise ValueError("Instrument, simultaneous exposure or session loss cap exceeded")
        multiple = Decimal(str(management.target.multiple))
        if multiple < Decimal(str(limits.min_reward_risk)):
            raise ValueError("Reward multiple below the strategy minimum")
        if intent.entry.kind == "MARKET":
            price = trace["reference_price"]
        elif intent.entry.price and intent.entry.price.basis == "BID":
            price = intent.entry.price.value
        else:
            raise ValueError("Missing fixed BID entry price")
        entry = Decimal(str(price))
        long = intent.direction == "LONG"
        distance = (
            Decimal(str(management.initial_stop.distance)) * risk.PIP_SIZE[symbol] * (1 if long else -1)
        )
        cutoff = datetime.fromtimestamp(max(row["committed_ms"], row["end_ms"]) / 1000, UTC)
        plan = TradePlan(
            symbol=symbol,
            direction="BUY" if long else "SELL",
            strategy=strategy.name[:120],
            timeframe=strategy.timeframes.trigger,
            session="LONDON" if trace["london_enabled"] else "OTHER",
            context=f"Recording simulation {row['recording_id']} · {row['version_id']}",
            observation=f"Indicative BID only. Closed UTC ms {row['closed_ms']}. {PAPER}",
            evidence=f"Recording decision {key} · sequence {row['position']} · attempt {row['attempt']}",
            hypothesis=inputs.hypothesis,
            setup=f"Setup at {trace['setup_activated_at']} UTC seconds",
            trigger=f"{intent.entry.kind} intent · {trace['reason']}",
            invalidation=f"Fixed stop at {entry - distance}",
            management=canonical(management.model_dump(mode="json")),
            entry=entry,
            stop=entry - distance,
            target=entry + distance * multiple,
            equity_usd=inputs.equity_usd,
            risk_percent=pct,
            pip_value_per_lot_usd=inputs.pip_value_per_lot_usd,
            knowledge_cutoff_utc=cutoff.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        )
        sizing = risk.evaluate(plan)
        if Decimal(sizing["illustrative_lots"]) <= 0:
            raise ValueError("Risk budget below illustrative lot step")
    except (ValueError, DecimalException) as exc:
        raise HTTPException(422, str(exc)[:260]) from exc
    payload = {
        "origin": "RECORDING_SIMULATION",
        "decision_id": key,
        "plan": plan.model_dump(mode="json"),
        "inputs": inputs.model_dump(mode="json"),
        "risk": sizing,
        "paper_block": PAPER,
    }
    return plan, dict(payload, draft_id=fingerprint(payload))


@router.post("/{key}/draft")
def preview(key: str, inputs: Inputs):
    with db.transaction() as conn:
        return prepare(conn, key, inputs)[1]


@router.post("/{key}/resolve")
def resolve(key: str, choice: Choice):
    command = fingerprint(choice.model_dump(mode="json"))
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = saved(conn, key)
        if existing:
            if existing["payload"]["command"] != command:
                raise HTTPException(409, "This decision has already been reviewed")
        else:
            trade, now = None, db.utc_now()
            if choice.kind == "PLAN":
                if not choice.inputs or not choice.draft_id:
                    raise HTTPException(422, "Review the calculated draft before saving")
                plan, data = prepare(conn, key, choice.inputs)
                if data["draft_id"] != choice.draft_id:
                    raise HTTPException(409, "Risk inputs changed. Recalculate the draft.")
                trade = domain._id("TD")
                domain.insert_initial_plan(conn, trade, plan, data["plan"], now)
            else:
                if choice.inputs or choice.draft_id:
                    raise HTTPException(422, "Pass takes only a reason")
                proof(conn, key)
                data = {"origin": "RECORDING_SIMULATION", "decision_id": key}
            entry = JournalInput(
                kind="R",
                title=f"Recording {choice.kind.lower()} · {key[:12]}",
                content=f"{choice.note}\nResearch decision {key}",
                tags=["recording"],
                plan_reference={"trade_id": trade, "version": 1} if trade else None,
            )
            journal_id, _, _ = domain.insert_journal(conn, entry)
            data.update(journal_id=journal_id, command=command)
            conn.execute(
                "INSERT INTO automation_resolutions VALUES(?,?,?,?,?,?)",
                (key, choice.kind, trade, choice.note, canonical(data), now),
            )
            existing = saved(conn, key)
    domain.journal_materialize()
    return existing
