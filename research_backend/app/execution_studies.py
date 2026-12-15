"""Replay exits over one verified forward trade. Never mutate the source ledger."""

import json
from array import array
from collections import deque

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from . import db, forward_review
from .analysis_evidence import canonical
from .forward_engine import quote
from .portfolio_risk import DAY, MINUTE, STEP, Contract, fee
from .portfolio_routes import checked
from .strategy_evidence import fingerprint

router = APIRouter(prefix="/api/paper/execution-studies")


class Scenario(Contract):
    run: forward_review.Run
    chain: str = Field(pattern=r"^[a-f0-9]{64}$")
    seq: int = Field(ge=1, le=2**53 - 1)
    capacity: int = Field(default=10000000, ge=STEP, le=10000000, multiple_of=STEP)
    extra_slippage: int = Field(default=0, ge=0, le=500)
    extra_fee: int = Field(default=0, ge=0, le=10000)
    rollover_minute: int = Field(default=1320, ge=0, lt=1440)
    financing: int = Field(default=0, ge=-50000, le=50000)
    break_even: int = Field(default=0, ge=0, le=100000)
    trailing: int = Field(default=0, ge=0, le=100000)
    # Omit neutral settings so saved V1 hashes continue to reproduce.
    latency_ms: int = Field(default=0, ge=0, le=60000, exclude_if=lambda n: n == 0)
    impact_points: int = Field(default=0, ge=0, le=500, exclude_if=lambda n: n == 0)
    widen_points: int = Field(default=0, ge=0, le=500, exclude_if=lambda n: n == 0)

    @property
    def advanced(self):
        return bool(self.latency_ms or self.impact_points or self.widen_points)


def replay(config, trade, limits, ticks):
    """The original entry is fixed. Capacity applies once per recorded exit tick."""
    entry, *exits = trade["fills"]
    direction = 1 if entry["side"] == "BUY" else -1
    price = entry["price"]
    stop = entry["stop"]
    target = entry["target"]
    size = entry["quantity"]
    orders = {e["quote"]["sequence"]: e for e in exits}
    pending = gross = carry = best = 0
    # Constant latency preserves request order. Each unit can be committed only once.
    waiting = deque()
    queued = 0
    worst = None
    reason = ""
    fees = entry["fee"]
    remaining = size
    last = entry["ms"]
    ledger = []
    prices = 0
    cutoff = config.rollover_minute * MINUTE
    costs = {
        **limits,
        "fee_cents_per_lot": limits["fee_cents_per_lot"] + config.extra_fee,
    }
    for tick in ticks:
        q = quote(tick)
        if q["ms"] < last:
            raise ValueError("Non-monotone trade quotes")
        prices += 1
        boundaries = (q["ms"] - cutoff) // DAY - (last - cutoff) // DAY
        if boundaries:
            # Cost per standard lot, rounded away from zero for charges and down for credits.
            debit = (config.financing * remaining + 99999) // 100000
            carry += boundaries * debit
        last = q["ms"]
        side = q["bid"] if direction > 0 else q["ask"]
        side -= direction * config.widen_points
        if side <= 0:
            raise ValueError("Spread stress exceeds the executable price")
        excursion = direction * (side - price)
        best = max(best, excursion)
        worst = excursion if worst is None else min(worst, excursion)
        original = orders.get(q["sequence"])
        stop_hit = (side - stop) * direction <= 0
        protected = stop_hit or (side - target) * direction >= 0
        if config.latency_ms:
            free = remaining - queued
            if free and (protected or original):
                units = free if protected else min(free, original["quantity"])
                why = ("STOP" if stop_hit else "TARGET") if protected else original["reason"]
                waiting.append((last + config.latency_ms, units, why))
                queued += units
        elif protected:
            pending = remaining
            reason = "STOP" if stop_hit else "TARGET"
        elif original and pending < remaining:
            pending = min(remaining, pending + original["quantity"])
            reason = original["reason"]
        capacity = config.capacity
        while capacity and (pending or (waiting and waiting[0][0] <= last)):
            if waiting:
                due, units, reason = waiting.popleft()
                qty = min(units, capacity)
                queued -= qty
                if units > qty:
                    waiting.appendleft((due, units - qty, reason))
            else:
                qty = min(pending, capacity)
                pending -= qty
            capacity -= qty
            # Marginal price of the last unit in this slice, rounded adversely.
            used = config.capacity - capacity
            impact = (config.impact_points * used + config.capacity - 1) // config.capacity
            fill = side - direction * (
                limits["slippage_points"] + config.extra_slippage + impact
            )
            if fill <= 0:
                raise ValueError("Slippage exceeds the executable price")
            commission = fee(costs, qty)
            amount = (fill - price) * direction * (qty // STEP)
            gross += amount
            fees += commission
            remaining -= qty
            ledger.append(
                {
                    "sequence": q["sequence"],
                    "ms": last,
                    "price": fill,
                    "quantity": qty,
                    "reason": reason,
                    "gross": amount,
                    "fee": commission,
                    "remaining": remaining,
                }
            )
            if config.advanced:
                ledger[-1]["impact_points"] = impact
                if config.latency_ms:
                    ledger[-1]["requested_ms"] = due - config.latency_ms
        if not remaining:
            break
        # The updated stop first applies to the next observation.
        if config.break_even and best >= config.break_even:
            stop = direction * max(direction * stop, direction * price)
        if config.trailing and best > 0:
            stop = direction * max(
                direction * stop, direction * price + best - config.trailing
            )
    if not prices:
        raise ValueError("Missing exit observations")
    net = None if remaining else gross - fees - carry
    return {
        "status": "UNPRICED" if remaining else "CLOSED",
        "remaining": remaining,
        "gross": gross,
        "fees": fees,
        "financing": carry,
        "net": net,
        "original_net": trade["net"],
        "delta": None if remaining else net - trade["net"],
        "fills": ledger,
        "observations": prices,
        "mae_points": max(0, -worst),
        "mfe_points": best,
        "last_stop": stop,
    }


def calculate(config):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        row, spec, state = forward_review.eligible(conn, config.run)
        if row["chain"] != config.chain:
            raise ValueError("Forward chain changed")
        # Only manage() knows the original worker's observation clock and halt fences.
        close = conn.execute("SELECT payload FROM forward_events WHERE run=? AND seq=?",
                             (config.run, config.seq)).fetchone()
        if not close:
            raise ValueError("Unknown verified trade close")
        order = json.loads(close[0]).get("order_id")
        accepted = array("Q")

        def collect(key, sequence):
            if key == order:
                accepted.append(sequence)

        _, trades = forward_review.project(conn, row, spec, state, 2000, collect)
        trade = next((t for t in trades if t["seq"] == config.seq), None)
        if not trade:
            raise ValueError("Unknown verified trade close")
        left = trade["fills"][0]["quote"]["sequence"]
        right = trade["fills"][-1]["quote"]["sequence"]
        ticks = conn.execute(
            """SELECT * FROM recorded_ticks WHERE recording_id=? AND sequence>?
            AND sequence<=? AND symbol=? AND late=0 ORDER BY sequence""",
            (row["recording"], left, right, trade["symbol"]),
        )
        if not accepted or accepted[-1] != right or accepted[0] <= left:
            raise ValueError("Inconsistent executable quote range")

        def eligible_ticks():
            for seq in accepted:
                for tick in ticks:
                    if tick["sequence"] == seq:
                        yield tick
                        break
                    if tick["sequence"] > seq:
                        raise ValueError("Missing verified quote")
                else:
                    raise ValueError("Truncated verified tape")

        report = replay(config, trade, state["limits"], eligible_ticks())
        return {
            "model": "FORWARD_EXIT_V2" if config.advanced else "FORWARD_EXIT_V1",
            "scenario": config.model_dump(),
            "report": report,
            "order_routing": False,
        }


@router.post("")
def create(config: Scenario):
    with checked():
        evidence = calculate(config)
        digest = fingerprint(evidence)
        with db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row, _, _ = forward_review.eligible(conn, config.run)
            if row["chain"] != config.chain:
                raise ValueError("Account changed while replaying")
            conn.execute(
                """INSERT INTO execution_studies VALUES(?,?,?,?)
                          ON CONFLICT(digest) DO NOTHING""",
                (
                    digest,
                    canonical(config.model_dump()),
                    canonical(evidence),
                    db.utc_now(),
                ),
            )
    return {**evidence, "digest": digest}


@router.get("")
def history(
    run: str = Query(pattern="^FW-[a-f0-9]{32}$"), seq: int = Query(ge=1, le=2**53 - 1)
):
    return db.rows(
        """SELECT digest,created FROM execution_studies WHERE json_extract(configuration,'$.run')=?
        AND json_extract(configuration,'$.seq')=? ORDER BY rowid DESC LIMIT 20""",
        (run, seq),
    )


@router.get("/{digest}")
def reproduce(digest: str):
    row = db.one("SELECT * FROM execution_studies WHERE digest=?", (digest,))
    if not row:
        raise HTTPException(404, "Unknown stress study")
    with checked():
        data = calculate(Scenario.model_validate(json.loads(row["configuration"])))
        if fingerprint(data) != digest or canonical(data) != row["evidence"]:
            raise ValueError("Study no longer reproduces")
        return {**data, "digest": digest}
