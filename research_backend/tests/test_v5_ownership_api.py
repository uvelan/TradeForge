from uuid import uuid4

from fastapi.testclient import TestClient
from test_v5_india_ownership import fixture, panel

from research_backend.app.ownership_views.api import Receipt, ReviewConflict, build


def test_only_current_review_intent_and_same_origin():
    p = panel(*fixture(), (), now_ms=101)

    class Offline:
        rows = (p,)
        saved = []

        def current(self, _):
            return self.rows

        def valid(self, _, item):
            return item == p

        def submit(self, _, intent):
            if self.saved:
                raise ReviewConflict
            self.saved.append(intent)
            return Receipt(key=intent.key, decision=intent.decision, review_version=1)

    source = Offline()
    origin = "https://fixture.invalid"
    c = p.case
    data = dict(
        case_id=c.case_id,
        portfolio=c.portfolio,
        version=c.version,
        review_version=c.review_version,
        scope=c.snapshot.scope.model_dump(),
        snapshot_id=c.snapshot.id,
        vector=p.vector,
        key=str(uuid4()),
        decision="defer",
    )
    path = "/v2/ownership/reviews"
    cases = "/v2/ownership/cases"
    with TestClient(build(source, lambda: 101, origin=origin)) as client:
        assert client.get(cases).json() == [p.model_dump(mode="json")]
        source.rows = (p, p)
        assert client.get(cases).status_code == 403
        assert client.post(path, json=data).status_code == 403
        client.headers["origin"] = origin
        assert client.post(path, json=data | {"quantity": 1}).status_code == 403
        assert client.post(path, json=data | {"note": "x" * 4096}).status_code == 413
        saved = client.post(path, json=data)
        assert saved.json()["decision"] == "defer" and saved.headers["cache-control"] == "no-store"
        assert client.post(path, json=data | {"decision": "accept"}).status_code == 409
        assert len(source.saved) == 1


def test_shorter_lease_survives_journal_binding_and_render():
    from research_backend.app.evidence_reader_v2 import Grant, Publication
    from research_backend.app.ownership_views.api import bind_review

    args = fixture(expiry=102)
    p = panel(*args, (), now_ms=101)
    e = args[0].evidence
    sources = tuple(row.source for row in e.coverage)
    grant = Grant(
        snapshot=e.snapshot,
        reconciled=True,
        enabled=True,
        operations=("case",),
        current_sources=sources,
        historical_sources=sources,
        cases=(args[1],),
    )
    bound = bind_review(p, Publication(grant=grant, evidence=e))
    assert bound.grant.snapshot.expires_ms == 102 < e.snapshot.expires_ms

    class Cached:
        def current(self, _):
            return (p,)

        def valid(self, *_):
            return True

    with TestClient(build(Cached(), lambda: 103, origin="https://fixture.invalid")) as client:
        assert client.get("/v2/ownership/cases").status_code == 403
