"""Fixed training snapshots implementing ReadOnlyBroker. No terminal or network."""

import json
from dataclasses import asdict, dataclass
from decimal import Decimal, localcontext
from enum import StrEnum

from .broker_contracts import (
    AccountMode,
    AccountSnapshot,
    BrokerCapabilities,
    BrokerEvent,
    BrokerOrderAck,
    Fill,
    InstrumentSpecification,
    OrderIntent,
    OrderStatus,
    PreTradeRiskDecision,
    RiskEvidence,
    RiskLimits,
    Side,
    _validate_page,
    evaluate,
)


class Scenario(StrEnum):
    FILL = "FILL"
    SPLIT = "SPLIT"
    CANCEL = "CANCEL"
    PARTIAL_CANCEL = "PARTIAL_CANCEL"
    REJECT = "REJECT"
    STALE = "STALE"
    FUTURE = "FUTURE"
    WIDE = "WIDE"
    MOVED = "MOVED"
    CLOSED = "CLOSED"
    DISCONNECTED = "DISCONNECTED"
    DISABLED = "DISABLED"
    EXPOSURE = "EXPOSURE"
    LOSS = "LOSS"
    BUSY = "BUSY"
    UNKNOWN = "UNKNOWN"
    CURRENCY = "CURRENCY"


@dataclass(frozen=True)
class SimulatedBroker:
    snapshot: AccountSnapshot
    spec: InstrumentSpecification
    intent: OrderIntent
    evidence: RiskEvidence
    limits: RiskLimits
    decision: PreTradeRiskDecision
    ack: BrokerOrderAck | None
    events: tuple[BrokerEvent, ...]

    def capabilities(self):
        return BrokerCapabilities(
            id="training-v1",
            reads_account=True,
            reads_instrument=True,
            reads_events=True,
        )

    def account(self):
        return self.snapshot

    def instrument(self, symbol):
        return self.spec if self.spec.symbol == symbol else None

    def events_after(self, sequence, *, limit):
        _validate_page(sequence, limit)
        return self.events[sequence : sequence + limit]

    def export(self):
        filled = sum(int(e.fill.quantity) for e in self.events if e.fill)
        requested = int(self.intent.quantity)
        status = self.events[-1].status if self.events else "BLOCKED"
        if (
            not 0 <= filled <= requested
            or (status == OrderStatus.FILLED and filled != requested)
            or (status in ("BLOCKED", OrderStatus.REJECTED) and filled)
        ):
            raise ValueError("Fixture does not reconcile")
        # Decimal quote strings retain the instrument's precision in JSON.
        return json.loads(
            json.dumps(
                {
                    **asdict(self),
                    "source": "SYNTHETIC_BROKER_V1",
                    "capabilities": asdict(self.capabilities()),
                    "status": status,
                    "filled_units": filled,
                    "unfilled_units": requested - filled,
                },
                default=str,
            )
        )


def simulate(key: str, scenario: Scenario, symbol: str, side: Side, units: int):
    if (
        not isinstance(scenario, Scenario)
        or not isinstance(side, Side)
        or symbol not in ("EURUSD", "GBPUSD")
    ):
        raise ValueError("Invalid exercise")
    if type(units) is not int or not 1 <= units <= 1_000_000:
        raise ValueError("Invalid quantity")
    if scenario in (Scenario.SPLIT, Scenario.PARTIAL_CANCEL) and units < 2000:
        raise ValueError("Partial fills require at least two 1,000-unit steps")
    stamp = 1_700_000_000_000
    bid_points = 108000 if symbol == "EURUSD" else 125000
    ask_points = bid_points + (80 if scenario == Scenario.WIDE else 20)
    with localcontext() as ctx:
        ctx.prec = 30
        bid, ask = Decimal(bid_points).scaleb(-5), Decimal(ask_points).scaleb(-5)
        executable = ask if side == Side.BUY else bid
        reference = executable + (
            Decimal("0.00050") if scenario == Scenario.MOVED else Decimal("0.00000")
        )
        exposure = executable * units
    account = AccountSnapshot(
        id=key + "-account",
        mode=AccountMode.UNKNOWN if scenario == Scenario.UNKNOWN else AccountMode.DEMO,
        currency="EUR" if scenario == Scenario.CURRENCY else "USD",
        as_of_ms=stamp,
        connected=scenario != Scenario.DISCONNECTED,
        exposure=Decimal(149900 if scenario == Scenario.EXPOSURE else 0),
        realized_daily_loss=Decimal(200 if scenario == Scenario.LOSS else 0),
        active_orders=2 if scenario == Scenario.BUSY else 0,
    )
    spec = InstrumentSpecification(
        id=key + "-spec",
        symbol=symbol,
        tick_size=Decimal("0.00001"),
        quantity_step=Decimal(1000),
        minimum_quantity=Decimal(1000),
        maximum_quantity=Decimal(100000),
        as_of_ms=stamp,
    )
    intent = OrderIntent(
        id=key + "-intent",
        symbol=symbol,
        side=side,
        quantity=Decimal(units),
        reference_price=reference,
    )
    evidence = RiskEvidence(
        now_ms=stamp,
        quote_ms=stamp + {Scenario.STALE: -5001, Scenario.FUTURE: 1}.get(scenario, -50),
        bid=bid,
        ask=ask,
        market_open=scenario != Scenario.CLOSED,
        disabled=scenario == Scenario.DISABLED,
        prospective_exposure=exposure,
    )
    limits = RiskLimits(
        currency="USD",
        max_age_ms=5000,
        max_spread=Decimal("0.00030"),
        max_deviation=Decimal("0.00010"),
        max_exposure=Decimal(150000),
        max_daily_loss=Decimal(200),
        max_active_orders=2,
    )
    decision = evaluate(
        intent, account, spec, evidence, limits, decision_id=key + "-risk"
    )
    events = []
    order = key + "-order"

    def emit(status, qty=0):
        number = len(events) + 1
        fill = (
            Fill(
                id=f"{key}-fill-{number}",
                order_id=order,
                quantity=Decimal(qty),
                price=executable,
                observed_at_ms=stamp + number * 100,
            )
            if qty
            else None
        )
        events.append(
            BrokerEvent(
                id=f"{key}-event-{number}",
                sequence=number,
                order_id=order,
                status=status,
                fill=fill,
            )
        )

    ack = None
    if decision.passed_checks:
        state = (
            OrderStatus.REJECTED
            if scenario == Scenario.REJECT
            else OrderStatus.ACKNOWLEDGED
        )
        ack = BrokerOrderAck(
            id=key + "-ack", intent_id=intent.id, order_id=order, status=state
        )
        emit(state)
        if state == OrderStatus.ACKNOWLEDGED:
            remaining = units
            if scenario in (Scenario.SPLIT, Scenario.PARTIAL_CANCEL):
                first = units // 2000 * 1000
                emit(OrderStatus.PARTIALLY_FILLED, first)
                remaining -= first
            if scenario in (Scenario.CANCEL, Scenario.PARTIAL_CANCEL):
                emit(OrderStatus.CANCELED)
            else:
                emit(OrderStatus.FILLED, remaining)
    return SimulatedBroker(
        account, spec, intent, evidence, limits, decision, ack, tuple(events)
    )
