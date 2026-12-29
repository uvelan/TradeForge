"""No client library or remote transport. Each fake caller opens its own connection."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest

from research_backend.app.replay.meter import (
    FLEXIBLE,
    PLANNED,
    PLANS,
    RESERVE,
    USD,
    WORK_LIMIT,
    Gateway,
    MeterError,
    Policy,
    Prompt,
    Rate,
    Request,
    Usage,
)

MONTH = 31 * 86_400_000  # First UTC rollover from January 1970.
ENABLED = Policy(True, True, True, True)
COST = 45 * USD
EXPENSIVE = Rate(5_000 * USD, 10_000 * USD, 0, MONTH + 1000)
FULL = Usage(6000, 1000, 500, COST, "investigate")


def request(i=1):
    return Request(f"local-{i}", (f"evidence-{i}",), Prompt("audit", "delay", i))


def gateway(path, **overrides):
    defaults = dict(
        clock=lambda: MONTH - 1,
        policy=lambda: ENABLED,
        authorize_prompt=lambda ids, body: True,
        rate=lambda model: EXPENSIVE,
    )
    return Gateway(path, **{**defaults, **overrides})


@pytest.fixture
def meter(tmp_path):
    instance = gateway(tmp_path / "ledger")
    instance.initialize()
    return instance


def test_illustrative_prices_and_ceiling_are_distinct():
    assert sum(p.illustrative_calls * p.illustrative_cost for p in PLANS.values()) == PLANNED == 81 * USD
    assert WORK_LIMIT == PLANNED + FLEXIBLE == 90 * USD
    assert WORK_LIMIT + RESERVE == 100 * USD
    for plan in PLANS.values():
        fees = (750_000, 4_500_000) if plan.model == "mini" else (2_500_000, 15_000_000)
        assert Rate(*fees, 0, 1).cost(plan.inputs, plan.outputs) == plan.illustrative_cost
    assert Rate(1, 1, 0, 1).cost(1, 1) == 1


def test_concurrent_last_slot_keeps_the_external_reserve_intact(meter):
    meter.submit(request())
    meter.settle(request().request_id, FULL)
    barrier = Barrier(4)

    def race(i):
        caller = gateway(meter.path)
        barrier.wait(timeout=5)
        try:
            return caller.submit(request(i)).ceiling
        except MeterError as exc:
            assert str(exc) == "work limit"
            return 0

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(race, range(2, 6))) == COST
    state = meter.snapshot()
    assert state.spent == state.reserved == COST and state.remaining == 0 and state.dispatches == 2


def test_concurrent_replays_pin_the_rate_and_charge_once(meter):
    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(lambda _: gateway(meter.path).submit(request()), range(8)))
    assert len(set(replies)) == 1 and meter.snapshot().dispatches == 1
    with pytest.raises(MeterError, match="conflict"):
        meter.submit(replace(request(2), request_id=request().request_id))
    with pytest.raises(MeterError, match="duplicate"):
        meter.submit(replace(request(), request_id="retry"))
    changed = gateway(meter.path, rate=lambda model: None)
    usage = Usage(1000, 200, 100, 8 * USD, "retain")
    first = changed.settle(request().request_id, usage)
    assert changed.settle(request().request_id, usage) == meter.submit(request()) == first
    state = meter.snapshot()
    assert state.reserved == 0 and state.spent == usage.charged and state.remaining == 82 * USD


def test_lost_ack_across_month_remains_held(meter):
    before = meter.submit(request())
    restarted = gateway(meter.path, clock=lambda: MONTH)
    assert restarted.submit(request()) == before
    with pytest.raises(MeterError, match="DAILY"):
        restarted.submit(request(2))
    assert restarted.reconcile(0).reserved == COST
    restarted.submit(request(2))
    assert restarted.snapshot().remaining == 0
    restarted.settle(request().request_id, FULL)
    state = restarted.reconcile(COST)
    assert state.spent == 0 and state.lifetime_spent == COST and state.reserved == COST


@pytest.mark.parametrize(
    "patch",
    [
        dict(enabled=False),
        dict(data_consent=False),
        dict(spend_consent=False),
        dict(exclusive=False),
        dict(exclusive=1),
        dict(project="other"),
    ],
)
def test_no_consent_or_bypass(meter, patch):
    with pytest.raises(MeterError):
        gateway(meter.path, policy=lambda: replace(ENABLED, **patch)).submit(request())
    assert meter.snapshot().dispatches == 0


def test_default_disabled_and_missing_ledger(tmp_path):
    g = Gateway(tmp_path / "missing", clock=lambda: 0, authorize_prompt=lambda *_: True, rate=lambda _: EXPENSIVE)
    with pytest.raises(MeterError, match="meter unavailable"):
        g.submit(request())
    assert not g.path.exists()
    g.initialize()
    with pytest.raises(MeterError, match="disabled"):
        g.submit(request())
    with pytest.raises(FileExistsError):
        g.initialize()


@pytest.mark.parametrize(
    "rate",
    [
        None,
        replace(EXPENSIVE, expires_ms=MONTH - 1),
        replace(EXPENSIVE, input_per_million=True),
        replace(EXPENSIVE, valid_from_ms=MONTH),
    ],
)
def test_stale_or_invalid_pricing_freezes_all_callers(meter, rate):
    with pytest.raises(MeterError, match="UNKNOWN_RATE"):
        gateway(meter.path, rate=lambda _: rate).submit(request())
    assert meter.snapshot().frozen
    with pytest.raises(MeterError, match="UNKNOWN_RATE"):
        meter.submit(request())


def test_price_expires_during_authorization(meter):
    now = MONTH - 1

    def rate(_):
        nonlocal now
        now += 1
        return EXPENSIVE

    with pytest.raises(MeterError, match="CLOCK_BOUNDARY"):
        gateway(meter.path, clock=lambda: now, rate=rate).submit(request())
    assert meter.snapshot().frozen and meter.snapshot().dispatches == 0


def test_project_receipt_disagreement_freezes_dispatch(meter):
    meter.submit(request())
    meter.settle(request().request_id, FULL)
    with pytest.raises(MeterError, match="USAGE_CONFLICT"):
        meter.settle(request().request_id, replace(FULL, verdict="retain"))
    with pytest.raises(MeterError, match="TOTAL_MISMATCH"):
        meter.reconcile(COST - 1)
    assert meter.snapshot().frozen
    assert not meter.reconcile(COST).frozen


@pytest.mark.parametrize(
    "patch",
    [
        dict(charged=0),
        dict(output_tokens=1001),
        dict(input_tokens=6001),
        dict(reasoning_tokens=501),
        dict(input_tokens=True),
        dict(verdict="run command"),
    ],
)
def test_unverified_usage_preserves_reservation(meter, patch):
    meter.submit(request())
    with pytest.raises(MeterError, match="USAGE_MISMATCH"):
        meter.settle(request().request_id, replace(FULL, **patch))
    state = meter.snapshot()
    assert state.frozen and state.reserved == COST and state.spent == 0


def test_prompt_disclosure_is_exact_and_positive_only(meter):
    payload = request().prompt.encode()
    g = gateway(meter.path, authorize_prompt=lambda ids, data: ids == request().sources and data == payload)
    for invalid in [
        replace(request(), sources=("sealed",)),
        replace(request(), prompt=Prompt("audit", "cost", 1)),
        replace(request(), prompt=Prompt("risk", "delay", 1)),
        replace(request(), prompt=Prompt("audit", "send raw ticks and balances", 1)),
        replace(request(), prompt=Prompt("audit", "delay", True)),
    ]:
        with pytest.raises(MeterError):
            g.submit(invalid)
    assert g.snapshot().dispatches == 0
    g.submit(request())
    raw = meter.path.read_bytes()
    assert payload in raw and b"local-1" not in raw and b"evidence-1" not in raw


def test_rate_expiry_and_consent_revocation_during_admission(meter):
    now = MONTH - 1

    def expires(_):
        nonlocal now
        rate = replace(EXPENSIVE, expires_ms=now + 1)
        now += 1
        return rate

    # The last UTC day has no extra millisecond before midnight. Run inside the next day.
    now = MONTH
    g = gateway(meter.path, clock=lambda: now, rate=expires)
    g.reconcile(0)
    with pytest.raises(MeterError, match="UNKNOWN_RATE"):
        g.submit(request())
    assert g.snapshot().frozen and g.snapshot().dispatches == 0
    policy = ENABLED

    def revoke(_):
        nonlocal policy
        policy = replace(ENABLED, spend_consent=False)
        return EXPENSIVE

    g = gateway(meter.path, clock=lambda: now, rate=revoke, policy=lambda: policy)
    g.reconcile(0)
    with pytest.raises(MeterError, match="disabled"):
        g.submit(request())
    assert g.snapshot().dispatches == 0


def test_lineage_correction_during_pricing_leaves_no_charge_or_dispatch(meter):
    req = request()
    allowed = {(req.sources, req.prompt.encode())}
    checks = []

    def authorize(ids, payload):
        checks.append((ids, payload))
        return (ids, payload) in allowed

    def correct(_model):
        allowed.clear()
        return EXPENSIVE

    gateway_with_correction = gateway(meter.path, authorize_prompt=authorize, rate=correct)
    with pytest.raises(MeterError, match="disclosure"):
        gateway_with_correction.submit(req)
    assert checks == [(req.sources, req.prompt.encode())] * 2
    state = meter.snapshot()
    assert state.dispatches == state.reserved == state.spent == 0


def test_final_clock_callback_can_revoke_consent(meter):
    policy = ENABLED
    calls = 0

    def clock():
        nonlocal calls, policy
        calls += 1
        if calls == 2:
            policy = replace(policy, data_consent=1)
        return MONTH - 1

    with pytest.raises(MeterError, match="disabled"):
        gateway(meter.path, clock=clock, policy=lambda: policy).submit(request())
    state = meter.snapshot()
    assert state.dispatches == state.reserved == state.spent == 0
