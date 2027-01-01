"""No lifespan, storage, provider, or network. Exercise the real v2 read path."""

import asyncio

import httpx
import pytest
from pydantic import ValidationError

from research_backend.app import contracts_v2 as api
from research_backend.app.evidence_reader_v2 import Grant, LocalReader, Publication


def publication(venue="NSE", user="local"):
    scope = api.Scope(venue=venue, subject="TEST", horizon="session" if venue == "FX" else "swing", cutoff_ms=100)
    snap = api.Snapshot(
        scope=scope,
        principal=user,
        profile="desk",
        id="frozen",
        position=8,
        expires_ms=120,
        epochs=api.Epochs(**dict.fromkeys(api.Epochs.model_fields, 1)),
    )
    coverage = (
        api.Coverage(
            committed=6,
            source="official",
            state="partial",
            attempted_from_ms=1,
            attempted_ms=80,
            complete_from_ms=1,
            complete_through_ms=70,
            lag_ms=10,
            missing=("p2",),
            affected=("valuation",),
        ),
    )
    original = api.Claim(
        id="filing",
        scope=scope,
        source="official",
        origin="issuer",
        version="v1",
        status="original",
        supersedes=None,
        citation="original",
        title="Initial",
        published_ms=6,
        received_ms=10,
        available_ms=12,
        committed=2,
        receipt_position=1,
        precision_ms=1,
        uncertainty_ms=0,
        clock_domain="UTC",
    )
    corrected = original.model_copy(
        update={
            "version": "v2",
            "supersedes": "v1",
            "title": "Correction",
            "status": "amended",
            "citation": "revision",
            "available_ms": 18,
            "committed": 4,
        }
    )
    other = original.model_copy(update={"id": "second", "title": "Another"})
    key = api.CaseKey(case_id="example", portfolio="one", version=1, review_version=2)
    grant = Grant(
        snapshot=snap,
        reconciled=True,
        enabled=True,
        operations=("coverage", "event", "events", "case"),
        historical_sources=("official",),
        current_sources=("official",),
        cases=(key,),
    )
    case = api.Case(
        **key.model_dump(),
        snapshot=snap,
        coverage=coverage,
        claims=(corrected,),
        available_ms=95,
        committed=7,
        decision="wait",
        changed=("filing",),
        missing=("p2",),
        reasons=("partial",),
    )
    evidence = api.Evidence(snapshot=snap, coverage=coverage, claims=(other, corrected, original))
    return Publication(grant=grant, cases=(case,), evidence=evidence)


class Desk:
    def __init__(self, *cuts):
        self.user = "local"
        self.clock = 100
        self.grants = {(c.grant.snapshot.principal, c.grant.snapshot.scope): c.grant for c in cuts}
        self.scope = cuts[0].grant.snapshot.scope
        market = "FX" if self.scope.venue == "FX" else "INDIA"
        self.reader = LocalReader(
            market, "desk", cuts, lambda _: self.user, lambda u, s: self.grants.get((u, s)), clock_ms=lambda: self.clock
        )
        self.app = api.create_app(market, "desk", self.reader, lambda: self.clock)

    def get(self, path="/v2/news/events", status=200, **kwargs):
        async def call():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app), base_url="http://test", trust_env=False
            ) as client:
                return await client.get(path, params=self.scope.model_dump() | kwargs)

        response = asyncio.run(call())
        assert response.status_code == status, response.text
        assert response.headers["cache-control"] == "no-store"
        if status != 200:
            assert response.json() == {"code": next(k for k, v in api.STATUS.items() if v == status)}
        return response.json()


@pytest.mark.parametrize("venue", ["NSE", "BSE", "FX"])
def test_current_versions_and_original_evidence_are_distinct(venue):
    desk = Desk(publication(venue))
    first = desk.get(limit=1)
    assert [c["title"] for c in first["claims"]] == ["Correction"]
    assert first["omissions"] == 1
    cursor = first["next_cursor"]
    second = desk.get(limit=1, cursor=cursor)
    assert [c["id"] for c in second["claims"]] == ["second"]
    assert second["omissions"] == 0 and second["next_cursor"] is None
    assert desk.get(limit=1, cursor=cursor) == second
    detail = desk.get("/v2/news/events/filing")
    assert {c["citation"] for c in detail["claims"]} == {"original", "revision"}
    desk.get("/v2/news/events/missing", 404)
    coverage = desk.get("/v2/news/coverage")
    assert coverage["claims"] == [] and coverage["coverage"][0]["missing"] == ["p2"]


def test_continuation_binds_profile_principal_scope_limit_epoch_and_expiry():
    cut = publication()
    desk = Desk(cut, publication("BSE"), publication(user="other"))
    cursor = desk.get(limit=1)["next_cursor"]
    desk.get(status=409, cursor=cursor, limit=2)
    desk.get(status=409, cursor=cursor + "a", limit=1)
    desk.get(status=409, cursor=cursor, limit=1, venue="BSE")
    desk.user = "other"
    desk.get(status=409, cursor=cursor, limit=1)
    desk.user = "local"
    Desk(cut).get(status=409, cursor=cursor, limit=1)
    desk.clock = 120
    desk.get(status=409, cursor=cursor, limit=1)
    desk.clock = 101
    changed = cut.grant.snapshot.epochs.model_copy(update={"evidence": 2})
    newer = cut.grant.snapshot.model_copy(update={"epochs": changed})
    desk.grants["local", desk.scope] = cut.grant.model_copy(update={"snapshot": newer})
    desk.get(status=409, cursor=cursor, limit=1)


def test_case_portfolio_and_review_version_checked_before_read():
    desk = Desk(publication())
    path = "/v2/research/cases/example/evidence"
    assert desk.get(path, portfolio="one", version=1, review_version=2)["decision"] == "wait"
    desk.get(path, 403, portfolio="other", version=1, review_version=2)
    desk.get(path, 403, portfolio="one", version=1, review_version=3)


@pytest.mark.parametrize("change", [{"reconciled": False}, {"enabled": False}, {"operations": ("coverage",)}])
def test_no_read_without_authority(change, monkeypatch):
    cut = publication()
    desk = Desk(cut.model_copy(update={"grant": cut.grant.model_copy(update=change)}))
    monkeypatch.setattr(desk.reader, "read", lambda *_: pytest.fail("Unexpected retrieval"))
    desk.get(status=403)
    desk.user = None
    desk.get(status=403)


def test_current_rights_checked_even_on_inflight_reads(monkeypatch):
    desk = Desk(publication())
    read = desk.reader.read

    def revoke(*args):
        value = read(*args)
        desk.grants.clear()
        return value

    monkeypatch.setattr(desk.reader, "read", revoke)
    desk.get(status=403)
    desk.get("/v2/news/coverage", 403)


@pytest.mark.parametrize("right", ["current_sources", "historical_sources"])
def test_unauthorised_bundle_is_unpublishable(right):
    cut = publication()
    with pytest.raises(ValidationError, match="display rights"):
        Desk(cut.model_copy(update={"grant": cut.grant.model_copy(update={right: ()})}))


def test_late_original_never_reopens_retraction_and_branches_abstain():
    cut = publication()
    _, amended, original = cut.evidence.claims
    retraction = amended.model_copy(update={"version": "v3", "status": "retracted", "supersedes": "v2"})
    second = retraction.model_copy(update={"version": "v4", "supersedes": "v3"})
    after = amended.model_copy(update={"version": "v5", "supersedes": "v4"})
    late = original.model_copy(update={"available_ms": 99, "committed": 8})
    branch = amended.model_copy(update={"version": "other"})
    for claims, status in [
        ((retraction, amended, late), "retracted"),
        ((after, second, retraction, amended, late), "conflict"),
        ((amended, late), "amended"),
        ((amended, branch, original), "conflict"),
        ((amended,), "conflict"),
    ]:
        data = cut.evidence.model_copy(update={"claims": claims})
        desk = Desk(cut.model_copy(update={"evidence": data}))
        (row,) = desk.get()["claims"]
        assert row["status"] == status
        desk.get(
            "/v2/research/cases/example/evidence",
            200 if status == "amended" else 409,
            portfolio="one",
            version=1,
            review_version=2,
        )
        if status == "conflict":
            assert row["title"] == "Unresolved versions"
            history = desk.get("/v2/news/events/filing")
            assert {c["status"] for c in history["claims"]} == {"conflict"}
            assert {c["version"] for c in history["claims"]} == {c.version for c in claims}


def test_case_cannot_substitute_an_unpublished_claim():
    cut = publication()
    case = cut.cases[0]
    edited = case.claims[0].model_copy(update={"title": "Unpublished revision"})
    with pytest.raises(ValidationError, match="Case evidence"):
        Desk(cut.model_copy(update={"cases": (case.model_copy(update={"claims": (edited,)}),)}))
    fabricated = case.coverage[0].model_copy(update={"missing": ()})
    with pytest.raises(ValidationError, match="Case coverage"):
        Desk(cut.model_copy(update={"cases": (case.model_copy(update={"coverage": (fabricated,)}),)}))


def test_mixed_source_empty_and_invalid_interval_refused():
    cut = publication()
    (row,) = cut.evidence.coverage
    empty = row.model_copy(
        update={
            "state": "verified_empty",
            "attempted_ms": 100,
            "complete_through_ms": 100,
            "missing": (),
        }
    )
    with pytest.raises(ValidationError, match="source coverage"):
        api.Evidence(
            snapshot=cut.grant.snapshot,
            claims=cut.evidence.claims,
            coverage=(empty, row.model_copy(update={"source": "other"})),
        )
    with pytest.raises(ValidationError, match="interval"):
        api.Coverage.model_validate(row.model_copy(update={"attempted_from_ms": 81}))
    with pytest.raises(ValidationError, match="interval"):
        api.Coverage.model_validate(empty.model_copy(update={"attempted_from_ms": 90, "complete_from_ms": 0}))


def test_direct_reader_checks_deadline_without_http():
    cut = publication()
    desk = Desk(cut)
    snap = cut.grant.snapshot
    desk.clock = 120
    with pytest.raises(api.Expired):
        desk.reader.valid(None, snap)
    with pytest.raises(api.Expired):
        desk.reader.read(None, snap, "events", None, None, 10)
    desk.clock = 99
    with pytest.raises(api.Refused):
        desk.reader.valid(None, snap)
