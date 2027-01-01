"""Exercise the intent boundary without any database or service."""

from unittest.mock import Mock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from research_backend.app import contracts_v2 as api
from research_backend.app import review_v2 as review
from research_backend.app.evidence_reader_v2 import Grant, Publication
from tradeforge.storage_profiles import Profile


def fixture(tmp_path, market="INDIA"):
    profile = Profile(market, uuid4(), "42", tmp_path.resolve() / "data", tmp_path.resolve() / "backup")
    scope = api.Scope(
        venue="FX" if market == "FX" else "BSE",
        subject="TEST",
        horizon="session" if market == "FX" else "ownership",
        cutoff_ms=20,
    )
    snapshot = api.Snapshot(
        scope=scope,
        profile=str(profile.profile),
        principal="user",
        id="snapshot",
        position=3,
        expires_ms=40,
        epochs=api.Epochs(**dict.fromkeys(api.Epochs.model_fields, 1)),
    )
    coverage = api.Coverage(
        committed=2,
        source="filing",
        state="partial",
        attempted_ms=15,
        complete_through_ms=None,
        lag_ms=None,
        missing=("page",),
        affected=("valuation",),
    )
    evidence = api.Evidence(snapshot=snapshot, coverage=(coverage,), claims=())
    key = api.CaseKey(case_id="watch", version=2, portfolio="alpha", review_version=1)
    case = api.Case(
        **evidence.model_dump(),
        **key.model_dump(),
        available_ms=17,
        committed=3,
        decision="hold",
        changed=(),
        missing=("page",),
        reasons=("partial",),
    )
    grant = Grant(
        snapshot=snapshot,
        enabled=True,
        reconciled=True,
        operations=("case",),
        current_sources=("filing",),
        historical_sources=("filing",),
        cases=(key,),
    )
    cut = Publication(grant=grant, evidence=evidence, cases=(case,))
    intent = review.Intent(
        **key.model_dump(),
        scope=scope,
        snapshot_id=snapshot.id,
        vector=review.bindings(case)[1],
        key=uuid4(),
        decision="defer",
    )
    return profile, cut, intent


@pytest.mark.parametrize("market", ["INDIA", "FX"])
def test_retries_reach_authoritative_cas_only_after_current_permission(tmp_path, monkeypatch, market):
    profile, cut, intent = fixture(tmp_path, market)
    write = Mock(return_value=1)
    monkeypatch.setattr(review.review_journal, "append", write)
    retry = intent.model_copy(update={"review_version": 0})
    result = review.submit(None, profile, "user", cut, retry, lambda: 21)
    assert result.review_version == 1 and result.key == retry.key
    assert write.call_args.kwargs["expected"] == 0 and write.call_args.kwargs["vector"] == intent.vector
    assert write.call_args.kwargs["displayed"] == 1
    assert write.call_args.kwargs["actor"] == "user" and write.call_args.kwargs["position"] == 3
    for changes in ({"enabled": False}, {"reconciled": False}, {"operations": ()}):
        with pytest.raises(PermissionError):
            review.submit(
                None,
                profile,
                "user",
                cut.model_copy(update={"grant": cut.grant.model_copy(update=changes)}),
                retry,
                lambda: 21,
            )
    for user, now in (("other", 21), ("user", 19), ("user", 40), ("user", True)):
        with pytest.raises(PermissionError):
            review.submit(None, profile, user, cut, retry, lambda now=now: now)
    assert write.call_count == 1


def test_no_implicit_mutation_or_client_selected_authority(tmp_path, monkeypatch):
    profile, cut, intent = fixture(tmp_path)
    write = Mock()
    monkeypatch.setattr(review.review_journal, "append", write)
    for changes in ({"decision": "buy"}, {"shares": 1}, {"actor": "user"}, {"risk": 0.5}, {"vector": "bad"}):
        with pytest.raises(ValidationError):
            review.submit(None, profile, "user", cut, intent.model_copy(update=changes), lambda: 21)
    for changes in (
        {"portfolio": "beta"},
        {"case_id": "other"},
        {"version": 3},
        {"snapshot_id": "next"},
        {"scope": intent.scope.model_copy(update={"venue": "NSE"})},
        {"review_version": 2},
        {"vector": "f" * 64},
    ):
        with pytest.raises((PermissionError, review.review_journal.ReviewConflict)):
            review.submit(None, profile, "user", cut, intent.model_copy(update=changes), lambda: 21)
    write.assert_not_called()


def test_vector_includes_each_authority_head_but_excludes_actor_and_review_head(tmp_path):
    _, cut, _ = fixture(tmp_path)
    case = cut.cases[0]
    snap = case.snapshot
    scope, vector = review.bindings(case)
    other = case.model_copy(update={"review_version": 3, "snapshot": snap.model_copy(update={"principal": "another"})})
    assert review.bindings(other) == (scope, vector)
    assert review.bindings(case.model_copy(update={"portfolio": "beta"}))[0] != scope
    for field in api.Epochs.model_fields:
        revised = snap.model_copy(update={"epochs": snap.epochs.model_copy(update={field: 2})})
        key, basis = review.bindings(case.model_copy(update={"snapshot": revised}))
        assert key == scope and basis != vector


@pytest.mark.parametrize("status", ["amended", "retracted", "conflict"])
def test_superseded_evidence_cannot_receive_a_review(tmp_path, monkeypatch, status):
    profile, cut, intent = fixture(tmp_path)
    old = api.Claim(
        scope=intent.scope,
        id="event",
        origin="issuer",
        source="filing",
        version="old",
        status="original",
        supersedes=None,
        citation="ref",
        title="Old",
        published_ms=9,
        received_ms=11,
        available_ms=13,
        committed=1,
        receipt_position=1,
        clock_domain="UTC",
        precision_ms=1,
        uncertainty_ms=0,
    )
    newer = old.model_copy(update={"version": "new", "status": status, "supersedes": "old", "committed": 2})
    case = cut.cases[0].model_copy(update={"claims": (old,)})
    evidence = cut.evidence.model_copy(update={"claims": (old, newer)})
    cut = cut.model_copy(update={"cases": (case,), "evidence": evidence})
    intent = intent.model_copy(update={"vector": review.bindings(case)[1]})
    write = Mock()
    monkeypatch.setattr(review.review_journal, "append", write)
    with pytest.raises(review.review_journal.ReviewConflict):
        review.submit(None, profile, "user", cut, intent, lambda: 21)
    write.assert_not_called()
