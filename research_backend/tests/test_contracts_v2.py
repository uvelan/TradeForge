"""ASGI calls run in memory, without application startup, listeners or broker access."""

import asyncio

import httpx
import pytest
from pydantic import ValidationError

from research_backend.app import contracts_v2 as v2


class Reader:
    def __init__(self):
        self.live = True
        self.requests = 0
        self.override = {}
        self.response = {}
        self.claim = {}
        self.clock = 30

    def authorize(self, request, scope, kind, identity, cursor, limit):
        self.requests += 1
        if cursor:
            v2.reject("stale")

        epochs = {field: 1 for field in v2.Epochs.model_fields}
        snap = {
            "id": "snap",
            "position": 4,
            "epochs": epochs,
            "profile": "local",
            "principal": "user",
            "expires_ms": 40,
            "scope": scope,
            **self.override,
        }
        return v2.Snapshot.model_validate(snap)

    def read(self, request, snap, kind, identity, cursor, limit):
        if self.response.get("raise"):
            raise RuntimeError("private storage details")
        scope = snap.scope
        coverage = {
            "committed": 3,
            "source": "fixture",
            "state": "partial",
            "missing": ("page",),
            "affected": ("thesis",),
            "attempted_ms": 18,
            "complete_through_ms": 12,
            "lag_ms": 6,
        }
        claim = {
            "receipt_position": 2,
            "clock_domain": "UTC",
            "precision_ms": 1,
            "uncertainty_ms": 0,
            "id": "award",
            "source": "fixture",
            "scope": scope,
            "origin": "issuer",
            "version": "v1",
            "status": "original",
            "supersedes": None,
            "title": "Bidder status",
            "published_ms": 10,
            "received_ms": 15,
            "available_ms": 17,
            "committed": 4,
            "citation": "filing-1",
            **self.claim,
        }
        result = {"snapshot": snap, "coverage": (coverage,), "claims": () if kind == "coverage" else (claim,)}
        if kind == "case":
            result.update(
                case_id="watch",
                version=2,
                decision="wait",
                portfolio="test",
                review_version=3,
                committed=4,
                available_ms=18,
                changed=("award",),
                missing=("signed",),
                reasons=("unconfirmed",),
            )
        return {**result, **self.response}

    def valid(self, request, snapshot):
        return self.live and snapshot.principal == "user" and snapshot.epochs.rights == 1


def get(reader, path="/v2/news/events", query="", venue="NSE", market="INDIA", horizon="swing", metrics=None):
    api = v2.create_app(market, "local", reader, lambda: reader.clock, metrics=metrics)

    async def request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://test") as client:
            url = f"{path}?venue={venue}&horizon={horizon}&cutoff_ms=20&subject=TEST{query}"
            if "cases" in path:
                url += "&version=2&portfolio=test&review_version=3"
            return await client.get(url)

    response = asyncio.run(request())
    assert response.headers["cache-control"] == "no-store"
    return response


@pytest.mark.parametrize(
    ("market", "venue", "horizon"),
    [
        ("INDIA", "NSE", "intraday"),
        ("INDIA", "BSE", "ownership"),
        ("FX", "FX", "session"),
    ],
)
def test_standalone_contracts(market, venue, horizon):
    reader = Reader()
    schema = v2.create_app(market, "local", reader, lambda: reader.clock).openapi()
    assert len(schema["paths"]) == 4
    for path, definition in schema["paths"].items():
        assert set(definition) == {"get"}
        for code in ("200", "403", "404", "409", "422", "503"):
            assert "$ref" in definition["get"]["responses"][code]["content"]["application/json"]["schema"]
        path = path.replace("{id}", "watch" if "cases" in path else "award")
        res = get(reader, path, venue=venue, market=market, horizon=horizon)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["snapshot"]["scope"] == {
            "venue": venue,
            "subject": "TEST",
            "horizon": horizon,
            "cutoff_ms": 20,
        }
        assert body["coverage"][0]["state"] == "partial"
        assert body["claims"] == [] if "coverage" in path else body["claims"][0]["citation"] == "filing-1"
        if "cases" in path:
            assert body["decision"] == "wait" and body["missing"] == ["signed"]


@pytest.mark.parametrize(
    ("query", "code"),
    [
        ("&market=FX", 422),
        ("&venue=BSE", 422),
        ("&subject=OTHER", 422),
        ("&limit=101", 422),
        ("&cursor=wrong", 409),
    ],
)
def test_query_restrictions(query, code):
    reader = Reader()
    result = get(reader, query=query)
    assert result.status_code == code and set(result.json()) == {"code"}
    assert reader.requests == int(code == 409)


def test_market_identity_and_late_results():
    reader = Reader()
    assert get(reader, market="FX").status_code == 403
    assert get(reader, venue="FX").status_code == 403
    assert get(reader, horizon="session").status_code == 422
    assert reader.requests == 0
    assert get(reader, "/v2/news/events/other").status_code == 403
    assert get(reader, "/v2/research/cases/other/evidence").status_code == 403
    reader.override["profile"] = "other"
    assert get(reader).status_code == 403
    reader.override.clear()
    reader.live = False
    assert get(reader).status_code == 409
    reader.live, reader.clock = True, 40
    assert get(reader).status_code == 409
    reader.clock = 19
    assert get(reader).status_code == 422


@pytest.mark.parametrize(
    "mutation",
    [
        {"committed": 5},
        {"available_ms": 21},
        {"received_ms": 18},
        {"credential": "private"},
        {"published_ms": True},
        {"supersedes": "v1"},
    ],
)
def test_unusable_evidence_returns_no_payload(mutation):
    reader = Reader()
    reader.claim.update(mutation)
    result = get(reader)
    assert result.status_code == 503 and result.json() == {"code": "unavailable"}


def test_no_silent_fallback_or_unverified_complete():
    reader = Reader()
    reader.response["raise"] = True
    assert get(reader).json() == {"code": "unavailable"}
    with pytest.raises(ValidationError):
        v2.Coverage(
            committed=1,
            source="a",
            state="complete",
            attempted_ms=3,
            complete_through_ms=None,
            lag_ms=0,
            missing=(),
            affected=(),
        )


@pytest.mark.parametrize(
    "change", [{"committed": 5}, {"available_ms": 21}, {"review_version": 4}, {"portfolio": "other"}, {"version": 3}]
)
def test_immutable_assessment_and_review_head(change):
    reader = Reader()
    reader.response.update(change)
    assert get(reader, "/v2/research/cases/watch/evidence").status_code in (409, 503)


def test_bounds_and_revocation():
    reader = Reader()
    for value in (float("nan"), True, -1):
        reader.clock = value
        assert get(reader).status_code == 503
    reader.clock = 30
    reader.claim["uncertainty_ms"] = 5
    assert get(reader).status_code == 503
    reader.claim.clear()
    reader.response["next_cursor"] = "irrelevant"
    assert get(reader, "/v2/news/events/award").status_code == 503
    reader.response.clear()
    read = reader.read

    def revoke(*args):
        value = read(*args)
        reader.live = False
        return value

    reader.read = revoke
    assert get(reader, "/v2/news/events/other").status_code == 409


def test_no_complete_label_on_partial_interval():
    reader = Reader()
    coverage = {
        "committed": 4,
        "source": "fixture",
        "attempted_from_ms": 0,
        "complete_from_ms": 0,
        "state": "complete",
        "attempted_ms": 18,
        "complete_through_ms": 12,
        "lag_ms": 6,
        "missing": (),
        "affected": (),
    }
    reader.response["coverage"] = (coverage,)
    assert get(reader).status_code == 503
    coverage.update(attempted_ms=20, complete_through_ms=20, lag_ms=0)
    assert get(reader).status_code == 200
    reader.response["coverage"] = (coverage, coverage)
    assert get(reader).status_code == 503


@pytest.mark.parametrize("change", [{"uncertainty_ms": 2}, {"precision_ms": 3}])
def test_case_excludes_evidence_uncertain_at_decision_time(change):
    reader = Reader()
    reader.claim.update(change)
    assert get(reader).status_code == 200
    assert get(reader, "/v2/research/cases/watch/evidence").status_code == 503


def test_case_excludes_newer_coverage():
    reader = Reader()
    reader.response["available_ms"] = 17
    assert get(reader, "/v2/research/cases/watch/evidence").status_code == 503


@pytest.mark.parametrize("state", ["unknown", "stopped"])
def test_missing_attempt_is_explicit(state):
    reader = Reader()
    reader.response["coverage"] = (
        dict(
            committed=3,
            source="fixture",
            state=state,
            attempted_ms=None,
            complete_through_ms=None,
            lag_ms=None,
            missing=("data",),
            affected=("news",),
        ),
    )
    response = get(reader, "/v2/research/cases/watch/evidence")
    assert response.status_code == 200
    assert response.json()["coverage"][0]["attempted_ms"] is None


def test_metrics_count_guarded_attempts_without_inventing_model_admissions():
    metrics = v2.EvidenceMetrics("INDIA")
    reader = Reader()
    assert get(reader, metrics=metrics).status_code == 200
    reader.response = {"raise": True}
    assert get(reader, metrics=metrics).status_code == 503
    reader.clock = 40
    assert get(reader, metrics=metrics).status_code == 409
    reader.live = False
    assert get(reader, metrics=metrics).status_code == 409
    result = metrics.snapshot("INDIA")
    assert result["latency"]["reader"]["samples"] == 4
    assert {k: v for k, v in result["counts"].items() if v} == {"expired": 1, "unavailable": 1}
