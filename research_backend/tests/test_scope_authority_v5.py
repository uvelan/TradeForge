"""Synthetic verifier records only. No key material or operational approval."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from research_backend.app.policy_bounds import authority as auth


def checkpoint(sequence):
    return auth.Checkpoint(sequence=sequence, digest=f"{sequence:064x}")


def scope(market="INDIA"):
    return auth.Qualification(
        market=market,
        profile=uuid4(),
        scope=uuid4(),
        classification="independent",
        build="1" * 64,
        configuration="2" * 64,
        effective_policy="3" * 64,
        migration_manifest="4" * 64,
        generation=8,
        observation_start_ms=1,
        observation_end_ms=9,
        initial=checkpoint(1),
        closing=checkpoint(4),
    )


class Fixture:
    def __init__(self):
        self.records = {}
        self.now = 20
        self.rehearsal = auth.Rehearsal(self.verify, lambda: self.now)
        self.scope = scope()
        self.observation, self.approval = self.pair(self.scope)

    def verify(self, purpose, data, label):
        return self.records.get(label) == (purpose, data)

    def register(self, item):
        label = f"fixture-{len(self.records)}".encode()
        self.records[label] = (item.purpose, item.canonical())
        return auth.Receipt(statement=item, signature=label)

    def make(self, purpose, qualification, previous=None, **changes):
        head = previous.statement.head if previous else qualification.closing
        path = ()
        if purpose == "P24":
            path = tuple(
                auth.Link(previous_digest=checkpoint(n).digest, checkpoint=checkpoint(n + 1), reconciled=True)
                for n in (4, 5)
            )
            head = path[-1].checkpoint
        defaults = dict(
            qualification=qualification,
            purpose=purpose,
            issued_ms=previous.statement.issued_ms + 1 if previous else 10,
            expires_ms=30,
            prior_receipt=previous.statement.digest() if previous else None,
            head=head,
            path=path,
            checks=tuple(sorted(auth._REQUIRED[purpose])),
        )
        return self.register(auth.Statement(**(defaults | changes)))

    def pair(self, qualification):
        observation = self.make("P22", qualification)
        return observation, self.make("P24", qualification, observation)

    def reserve(self):
        self.rehearsal.reserve(self.scope, checkpoint(6), self.observation, self.approval)


@pytest.mark.parametrize("purpose", ["P25", "rollback"])
def test_one_reservation_until_same_scope_completion_and_no_inherited_authority(purpose):
    f = Fixture()
    other = scope("FX")
    fx = f.pair(other)
    run = f.rehearsal
    assert f.reserve() is None and run.pending
    with pytest.raises(PermissionError):
        run.reserve(other, checkpoint(6), *fx)
    for receipt in (f.approval, f.make(purpose, other, fx[1]), f.make(purpose, f.scope, fx[1])):
        with pytest.raises(PermissionError):
            run.finish(f.scope, checkpoint(6), receipt)
        assert run.pending
    with pytest.raises(PermissionError):
        run.finish(f.scope, checkpoint(6), f.make(purpose, f.scope, f.approval))
    f.now = 22
    closing = f.make(purpose, f.scope, f.approval, issued_ms=21)
    with pytest.raises(PermissionError):
        run.finish(f.scope, checkpoint(7), closing)
    assert run.pending
    assert run.finish(f.scope, checkpoint(6), closing) is None
    assert not run.pending
    with pytest.raises(PermissionError):
        f.reserve()
    run.reserve(other, checkpoint(6), *fx)
    assert run.pending


@pytest.mark.parametrize("field", list(auth.Qualification.model_fields))
def test_every_binding_must_match_even_when_both_receipts_are_authentic(field):
    f = Fixture()
    value = getattr(f.scope, field)
    if field == "market":
        value = "FX"
    elif field == "classification":
        value = "coupled"
    elif isinstance(value, auth.Checkpoint):
        value = checkpoint(value.sequence + 1)
    elif isinstance(value, int):
        value += 1
    elif isinstance(value, str):
        value = "a" * 64
    else:
        value = uuid4()
    mismatch = f.scope.model_copy(update={field: value})
    with pytest.raises(PermissionError):
        f.rehearsal.reserve(mismatch, checkpoint(6), f.observation, f.approval)
    assert not f.rehearsal.pending


def test_no_approved_coupled_campaign_or_cross_market_observation():
    f = Fixture()
    for kind in ("coupled", "pinned_campaign"):
        excluded = f.scope.model_copy(update={"classification": kind})
        with pytest.raises(PermissionError):
            f.rehearsal.reserve(excluded, checkpoint(6), *f.pair(excluded))
    foreign = f.pair(scope("FX"))[0]
    with pytest.raises(PermissionError):
        f.rehearsal.reserve(f.scope, checkpoint(6), foreign, f.make("P24", f.scope, foreign))
    assert not f.rehearsal.pending


def test_signature_prior_approval_freshness_and_strict_types():
    f = Fixture()
    altered = f.approval.statement.model_copy(update={"expires_ms": 35})
    for receipt in (
        f.approval.model_copy(update={"statement": altered}),
        f.approval.model_copy(update={"signature": f.observation.signature}),
        f.make("P24", f.scope, f.observation, prior_receipt="0" * 64),
        f.make("P24", f.scope, f.observation, issued_ms=10),
        f.make("P24", f.scope, f.observation, issued_ms=21),
        f.make("P24", f.scope, f.observation, expires_ms=20),
    ):
        with pytest.raises(PermissionError):
            f.rehearsal.reserve(f.scope, checkpoint(6), f.observation, receipt)
    with pytest.raises(ValidationError):
        f.rehearsal.reserve(f.scope.model_copy(update={"generation": True}), checkpoint(6), f.observation, f.approval)
    with pytest.raises(PermissionError):
        auth.Rehearsal(lambda *_: 1, lambda: 20).reserve(f.scope, checkpoint(6), f.observation, f.approval)
    expired = f.make("P22", f.scope, expires_ms=20)
    with pytest.raises(PermissionError):
        f.rehearsal.reserve(f.scope, checkpoint(6), expired, f.make("P24", f.scope, expired))
    assert not f.rehearsal.pending


def test_signed_gap_substitution_or_unreconciled_tail_rejected():
    f = Fixture()
    first, last = f.approval.statement.path
    for path in (
        (),
        (last,),
        (last, first),
        (first, first),
        (first, last.model_copy(update={"reconciled": False})),
        (first, last.model_copy(update={"previous_digest": "f" * 64})),
    ):
        approval = f.make("P24", f.scope, f.observation, path=path)
        with pytest.raises(PermissionError):
            f.rehearsal.reserve(f.scope, checkpoint(6), f.observation, approval)
    with pytest.raises(PermissionError):
        f.rehearsal.reserve(f.scope, checkpoint(7), f.observation, f.approval)
    assert not f.rehearsal.pending


def test_no_expiry_unlock_or_skipped_flatness_downgrade_and_rollback_checks():
    f = Fixture()
    for check in ("flat", "exclusive_writer", "peer_fenced", "no_replay", "orders_drained", "reservations_clear"):
        incomplete = tuple(sorted(auth._REQUIRED["P24"] - {check}))
        with pytest.raises(PermissionError):
            f.rehearsal.reserve(
                f.scope, checkpoint(6), f.observation, f.make("P24", f.scope, f.observation, checks=incomplete)
            )
    f.reserve()
    f.now = 22
    for purpose in ("P25", "rollback"):
        for check in auth._REQUIRED[purpose]:
            incomplete = tuple(sorted(auth._REQUIRED[purpose] - {check}))
            receipt = f.make(purpose, f.scope, f.approval, checks=incomplete, issued_ms=21)
            with pytest.raises(PermissionError):
                f.rehearsal.finish(f.scope, checkpoint(6), receipt)
            assert f.rehearsal.pending
    f.now = 30
    with pytest.raises(PermissionError):
        f.rehearsal.finish(f.scope, checkpoint(6), f.make("rollback", f.scope, f.approval, issued_ms=21))
    assert f.rehearsal.pending
