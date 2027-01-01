import pytest
from test_scope_authority_v5 import Fixture, checkpoint, scope

from scripts.research_rehearsal import FIRST, NEXT, Charter, Day, Drill, Restore, observe, research


def prepare(market):
    f = Fixture()
    f.now = 120
    q = scope(market).model_copy(update={"observation_end_ms": 100})
    calendar = tuple(f"D{i}" for i in range(1, 21))
    days = tuple(
        Day(
            scope=q,
            session=name,
            at_ms=i + 1,
            baseline=(name,),
            observed=(name,),
            net_minor=None,
            cost_minor=0,
            shadow_allocations=0,
            protection_misses=0,
            unreconciled=0,
        )
        for i, name in enumerate(calendar)
    )
    proof = Restore(
        scope=q,
        head=checkpoint(6),
        policy=q.effective_policy,
        exclusive=True,
        held=0,
        pending=0,
        unresolved=0,
        backup_quarantined=True,
        off_host_receipt="f" * 64,
        witness="f" * 64,
        copied_credentials=False,
        schedule_rearmed=False,
        checks=("tail", "loss_locks", "continuity", "protection", "schedule_return", "rollback", "reader", "audit"),
    )
    a = f.make("P22", q, issued_ms=101, expires_ms=200)
    b = f.make("P24", q, a, issued_ms=110, expires_ms=200)
    return f, q, calendar, days, proof, a, b


@pytest.mark.parametrize("market", ["INDIA", "FX"])
@pytest.mark.parametrize("purpose", ["P25", "rollback"])
def test_rehearse_without_authority(market, purpose):
    f, q, calendar, days, proof, a, b = prepare(market)
    drill = Drill(f.verify, lambda: f.now)
    assert observe(q, calendar, days) == dict(
        market=market, opportunities=20, missing=20, observed_net=0, cost=0, operational=False
    )
    drill.begin(q, calendar, days, proof.head, proof, a, b)
    assert drill.rehearsal.pending
    f.now = 130
    final = f.make(purpose, q, b, issued_ms=129, expires_ms=200)
    with pytest.raises(PermissionError):
        drill.close(q, proof.head, proof.model_copy(update={"held": 1}), final)
    assert drill.close(q, proof.head, proof, final) == "REHEARSAL_ONLY"
    assert not drill.rehearsal.pending
    with pytest.raises(PermissionError):
        drill.begin(q, calendar, days, proof.head, proof, a, b)


@pytest.mark.parametrize(
    "change",
    [
        dict(unresolved=1),
        dict(schedule_rearmed=True),
        dict(exclusive=False),
        dict(copied_credentials=True),
        dict(witness="0" * 64),
        dict(backup_quarantined=False),
        dict(policy="2" * 64),
        dict(pending=1),
        dict(checks=("audit",)),
    ],
)
def test_reject_incomplete_or_unsafe_transfer(change):
    f, q, calendar, days, p, a, b = prepare("FX")
    drill = Drill(f.verify, lambda: f.now)
    with pytest.raises(PermissionError):
        drill.begin(q, calendar, days, p.head, p.model_copy(update=change), a, b)
    assert not drill.rehearsal.pending


@pytest.mark.parametrize(
    "change",
    [dict(shadow_allocations=1), dict(observed=()), dict(protection_misses=1), dict(unreconciled=1), dict(at_ms=110)],
)
def test_observation_never_accepts_lost_opportunity(change):
    _, q, calendar, days, *_ = prepare("INDIA")
    with pytest.raises(ValueError):
        observe(q, calendar, days[:-1] + (days[-1].model_copy(update=change),))


def test_t25_before_t26():
    first = tuple(
        Charter(
            family=f,
            comparator="e" * 64,
            holdout=f"{i:064x}",
            config="a" * 64,
            minimum_blocks=20,
            owner="research",
            reviewer="independent",
            outcome="PENDING",
        )
        for i, f in enumerate(sorted(FIRST))
    )
    second = tuple(
        first[0].model_copy(update={"family": f, "holdout": f"{i:064x}"}) for i, f in enumerate(sorted(NEXT), 10)
    )
    assert research(first) == "HOLD"
    with pytest.raises(ValueError):
        research(first + second)
    reviewed = tuple(f.model_copy(update={"outcome": "HOLD"}) for f in first)
    assert research(reviewed + second) == "HOLD"
    with pytest.raises(ValueError):
        research(reviewed + second[:-1] + (second[-1].model_copy(update={"holdout": first[0].holdout}),))
