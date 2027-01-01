from copy import deepcopy

import pytest

from research_backend.app.policy_bounds import (
    Boundary,
    Checkpoint,
    Review,
    Slice,
    check_native,
    compare,
    fx_review,
    replay,
)


def view():
    slot = Slice(
        owner="desktop",
        outstanding=(("fill", 1), ("pending", 1)),
        uncommitted=1,
        priced=True,
        frozen=True,
        unlock_ms=30,
    )
    budget = Boundary(
        budget="common",
        unit="slots",
        maximum=4,
        consumed=0,
        reset_ms=100,
        slices=(slot,),
        slots=((0, "desktop"), (1, "desktop"), (2, "desktop")),
    )
    return Checkpoint(
        profile="desktop",
        policy="a" * 64,
        owner_generation=1,
        sequence=2,
        observed_ms=10,
        stopped=True,
        emergency=True,
        limits=(budget,),
        protection_owner="legacy",
        protection_due_ms=12,
    )


def test_no_cross_owner_allocation():
    base = view()
    cap = base.limits[0]
    assert cap.available == 1
    for change in (
        dict(slices=cap.slices * 2),
        dict(slots=cap.slots + ((0, "desktop"),)),
        dict(slots=cap.slots + ((3, "fx"),)),
        dict(maximum=5),
    ):
        with pytest.raises(ValueError):
            compare(base, base.model_copy(update={"limits": (cap.model_copy(update=change),)}))
    with pytest.raises(ValueError):
        Boundary(
            budget="gross",
            unit="INR",
            maximum=100,
            consumed=30,
            reset_ms=100,
            slices=(cap.slices[0].model_copy(update={"uncommitted": 70}),),
        )
    with pytest.raises(ValueError):
        Slice(
            owner="fx", outstanding=(("same", 20), ("same", 20)), uncommitted=2, priced=True, frozen=True, unlock_ms=50
        )


def test_retry_restart_and_protection():
    original = view()
    a = original.model_copy(update=dict(sequence=3, observed_ms=11))
    assert replay([(original, original), (original, original), (a, a)]) == 3
    with pytest.raises(ValueError):
        replay([])
    for change in (
        dict(sequence=4),
        dict(owner_generation=2),
        dict(stopped=False),
        dict(emergency=False),
        dict(observed_ms=1),
    ):
        after = a.model_copy(update=change)
        with pytest.raises(ValueError):
            replay([(original, original), (after, after)])
    for change in (
        dict(policy="f" * 64),
        dict(protection_owner="new"),
        dict(protection_due_ms=13),
        dict(owner_generation=True),
    ):
        with pytest.raises(ValueError):
            compare(original, original.model_copy(update=change))


def test_no_veto_reversal_or_waiting_past_window():
    request = Review(
        signal_ms=1,
        quote_ms=10,
        reviewed_ms=60000,
        valid_through_ms=65000,
        native_verdict="accepted",
        mandatory_vote="accepted",
        cost_complete=True,
        conversion_fresh=True,
    )
    assert fx_review(request) == "matches"
    for change in (
        dict(native_verdict="blocked"),
        dict(mandatory_vote="missing"),
        dict(conversion_fresh=False),
        dict(cost_complete=False),
        dict(reviewed_ms=60001),
        dict(valid_through_ms=59000),
    ):
        assert fx_review(request.model_copy(update=change)) == "hold"


def test_native_check_is_detached_and_detects_loss_reset():
    from research_backend.app.paper_budget import Account

    state = dict(
        account=Account(portfolio="p", currency="INR", capital=1000, risk_limit=10).model_dump(),
        pending={},
        positions={},
        cash=991,
        peak=1000,
        day_open=1000,
        unsettled=0,
    )
    prior = deepcopy(state)
    assert check_native(state, prior, None, 100) == (0, 0)
    assert state == prior
    with pytest.raises(ValueError):
        check_native(state, dict(prior, cash=1000), None, 100)
    with pytest.raises(ValueError):
        check_native(state, dict(prior, account=dict(prior["account"], risk_limit=11)), None, 100)


def test_identical_bad_replays_still_cannot_spend_stopped_capacity():
    a = view()
    cap = a.limits[0]
    part = cap.slices[0]
    extra = part.model_copy(update={"uncommitted": 0, "outstanding": part.outstanding + (("new", 1),)})
    trial = cap.model_copy(update={"slices": (extra,)})
    b = a.model_copy(update={"sequence": 3, "limits": (trial,)})
    with pytest.raises(ValueError, match="Frozen capacity"):
        replay([(a, a), (b, b)])


def test_native_fx_rounds_costs_and_enforces_conversion_freshness():
    from research_backend.app.paper_budget import Blocked, Conversion, convert

    rate = Conversion(evidence="f" * 64, inr_numerator=165, usd_denominator=2, observed_ms=10, received_ms=11)
    assert convert(-1, "USD", "INR", rate, 11) == -83
    assert convert(1, "USD", "INR", rate, 11) == 82
    with pytest.raises(Blocked, match="STALE_CONVERSION"):
        convert(-1, "USD", "INR", rate, 100_000_000)
