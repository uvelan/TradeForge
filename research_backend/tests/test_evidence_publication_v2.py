"""Offline profile projection, independent of the legacy headline cache."""

import json
from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

import pytest
from psycopg.pq import TransactionStatus

from research_backend.app import contracts_v2 as api
from research_backend.app import evidence_publication_v2 as pub
from research_backend.app.evidence_reader_v2 import Grant, LocalReader
from tradeforge.storage_profiles import Profile


def fixture(tmp_path, market="INDIA"):
    profile = Profile(market, uuid4(), "42", tmp_path.resolve() / "data", tmp_path.resolve() / "backup")
    scope = api.Scope(
        venue="NSE" if market == "INDIA" else "FX",
        subject="DEMO",
        horizon="swing" if market == "INDIA" else "session",
        cutoff_ms=1000,
    )
    snap = api.Snapshot(
        scope=scope,
        principal="demo",
        profile=str(profile.profile),
        id="ready",
        position=600,
        expires_ms=2000,
        epochs=api.Epochs(**dict.fromkeys(api.Epochs.model_fields, 1)),
    )
    grant = Grant(
        snapshot=snap,
        reconciled=True,
        enabled=True,
        operations=("events", "coverage", "event"),
        current_sources=("official",),
        historical_sources=("official",),
    )
    return profile, grant


def item(**changes):
    return dict(
        dict(
            subject="DEMO",
            origin="issuer",
            id="one",
            version="v1",
            supersedes=None,
            status="original",
            title="Synthetic",
            citation="test",
            published_ms=8,
            available_ms=30,
            clock_domain="UTC",
            precision_ms=1,
            uncertainty_ms=0,
        ),
        **changes,
    )


def row(position, *notices):
    return ("official", position, 20, 1, 18, json.dumps({"format": "news.v1", "notices": notices}))


@pytest.mark.parametrize("subject", ["", None, " ", "*"])
def test_before_limit_and_no_wildcard(tmp_path, subject):
    profile, grant = fixture(tmp_path)
    rows = [row(1, item()), row(2, item(id="blank", subject=subject, title="Not company news"))]
    rows.extend(row(i, item(subject="OTHER", id=str(i), available_ms=i + 50)) for i in range(3, 516))
    cut = pub._project(grant, sealed_ms=1000, rows=rows)
    reader = LocalReader(
        "INDIA", str(profile.profile), [cut], lambda _: "demo", lambda *_: grant, clock_ms=lambda: 1001
    )
    result = reader.read(None, grant.snapshot, "events", None, None, 1)
    assert [x.id for x in result.claims] == ["one"]
    assert not result.next_cursor and not result.omissions
    assert result.coverage[0].state == "unresolved"


@pytest.mark.parametrize("market", ["INDIA", "FX"])
def test_conservative_cutoff_and_population(tmp_path, market):
    profile, grant = fixture(tmp_path, market)
    assert pub._sources(profile, grant) == ["official"]
    assert pub._project(grant, sealed_ms=1000, rows=[]).evidence.coverage[0].state == "unknown"
    cut = pub._project(grant, sealed_ms=1000, rows=[row(2, item(available_ms=999, precision_ms=2, uncertainty_ms=1))])
    assert not cut.evidence.claims and cut.evidence.coverage[0].state == "partial"
    for bad in (
        row(601),
        row(5, item(available_ms=18)),
        row(1, item(), item(subject=None)),
        row(1, item(), item(subject="DIFFERENT")),
        row(1, item(subject="WILD*")),
    ):
        with pytest.raises(ValueError):
            pub._project(grant, sealed_ms=1000, rows=[bad])
    for update in (
        dict(enabled=False),
        dict(reconciled=False),
        dict(historical_sources=()),
        dict(current_sources=()),
        dict(operations=("case",)),
    ):
        with pytest.raises(PermissionError):
            pub._sources(profile, grant.model_copy(update=update))


def test_publisher_requires_fresh_storage_and_current_grants(tmp_path):
    profile, grant = fixture(tmp_path)
    snap = grant.snapshot
    authority = Mock(return_value=grant)
    conn = Mock()
    conn.info.transaction_status = TransactionStatus.IDLE
    conn.transaction.return_value = nullcontext()
    identity = Mock()
    identity.fetchone.return_value = (profile.cluster, 160001, str(profile.data))
    owner = Mock()
    owner.fetchone.return_value = (profile.profile, "INDIA", 1, 1, 600, 800)

    valid = Mock()
    valid.fetchone.return_value = (True,)
    witness = [(b"original",)]

    def execute(sql, *args):
        if "pg_catalog.sha256" in sql:
            return list(witness)
        if "publisher_instance" in sql:
            return identity
        if "publication_valid" in sql:
            return valid
        if "publication_head" in sql:
            return owner
        if "payload::text" in sql:
            return [row(1, item())]
        assert "READ ONLY" in sql or "search_path" in sql

    conn.execute.side_effect = execute

    def build():
        return pub.committed_reader(
            profile, lambda: nullcontext(conn), grant, lambda _: "demo", authority, clock_ms=lambda: 1001
        )

    original = owner.fetchone.return_value
    for late in (None, 1001, True, 0):
        owner.fetchone.return_value = (*original[:5], late)
        with pytest.raises(PermissionError):
            build()
    owner.fetchone.return_value = original
    reader = build()
    owner.fetchone.return_value = (*original[:5], 801)
    with pytest.raises(PermissionError):
        reader.valid(None, snap)
    owner.fetchone.return_value = original
    assert reader.valid(None, snap)
    for changed in ([], [(b"tombstone",)]):
        witness[:] = changed
        with pytest.raises(PermissionError, match="evidence changed"):
            reader.valid(None, snap)
    valid.fetchone.return_value = (False,)
    with pytest.raises(PermissionError):
        reader.valid(None, snap)
    witness[:] = [(b"original",)]
    valid.fetchone.return_value = (True,)
    identity.fetchone.return_value = ("43", 160001, str(profile.data))
    with pytest.raises(PermissionError, match="cluster"):
        build()
    identity.fetchone.return_value = (profile.cluster, 160001, str(profile.data))
    owner.fetchone.return_value = (profile.profile, "INDIA", 1, 1, 601)
    with pytest.raises(PermissionError):
        reader.valid(None, snap)
    conn.info.transaction_status = TransactionStatus.INTRANS
    with pytest.raises(PermissionError, match="fresh"):
        build()
    authority.return_value = None
    with pytest.raises(api.Refused):
        reader.valid(None, snap)


def test_repeat_delivery_preserves_first_evidence_and_conflicts_block(tmp_path):
    _, grant = fixture(tmp_path)
    sources = ("official", "relay")
    grant = grant.model_copy(update=dict(current_sources=sources, historical_sources=sources))
    first = row(1, item())
    second = ("relay", *row(2, item(available_ms=35))[1:])
    for rows in ((first, second), (second, first), (first, row(3, item(), item()))):
        (only,) = pub._project(grant, sealed_ms=1000, rows=rows).evidence.claims
        assert (only.committed, only.source, only.available_ms) == (1, "official", 30)
    with pytest.raises(ValueError, match="Disputed"):
        pub._project(grant, sealed_ms=1000, rows=[first, row(2, item(title="Different claim"))])


def test_local_commit_is_a_separate_causal_bound(tmp_path):
    _, grant = fixture(tmp_path)
    for stamp in (19, 1001, None):
        with pytest.raises(ValueError):
            pub._project(grant, [row(1, item())], stamp)
    with pytest.raises(ValueError):
        pub._project(grant, [row(1, item(clock_domain="device"))], 800)
    (claim,) = pub._project(grant, [row(1, item())], 800).evidence.claims
    assert claim.latest_ms == 800 and claim.available_ms == 30
