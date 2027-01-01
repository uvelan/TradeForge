"""Additive, unmounted read contracts. Only a local profile can supply a reader."""

from collections.abc import Callable
from typing import Annotated, Literal, Protocol

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.exceptions import HTTPException as HTTPError

from .evidence_metrics_v2 import EvidenceMetrics

Market = Literal["INDIA", "FX"]
Venue = Literal["NSE", "BSE", "FX"]
Horizon = Literal["intraday", "swing", "ownership", "session"]
ID = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.&-]*$")]
Stamp = Annotated[int, Field(ge=0, le=2**63 - 1)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, revalidate_instances="always")


class Scope(Record):
    venue: Venue
    subject: ID
    horizon: Horizon
    cutoff_ms: Stamp

    @model_validator(mode="after")
    def valid_horizon(self):
        if (self.venue == "FX") != (self.horizon == "session"):
            raise ValueError("Horizon not supported by venue")
        return self


class Epochs(Record):
    owner: Stamp
    evidence: Stamp
    identity: Stamp
    rights: Stamp
    policy: Stamp
    coverage: Stamp
    enablement: Stamp


class Snapshot(Record):
    scope: Scope
    profile: ID
    principal: ID
    id: ID
    position: Stamp
    epochs: Epochs
    expires_ms: Stamp


class Coverage(Record):
    committed: Stamp
    source: ID
    state: Literal[
        "complete", "verified_empty", "partial", "delayed", "stale", "unresolved", "archive_only", "stopped", "unknown"
    ]
    attempted_ms: Stamp | None
    complete_through_ms: Stamp | None
    attempted_from_ms: Stamp | None = None
    complete_from_ms: Stamp | None = None
    lag_ms: Stamp | None
    missing: tuple[ID, ...]
    affected: tuple[ID, ...]

    @model_validator(mode="after")
    def check_scope(self):
        for start, end in (
            (self.attempted_from_ms, self.attempted_ms),
            (self.complete_from_ms, self.complete_through_ms),
        ):
            if start is not None and (end is None or start > end):
                raise ValueError("Invalid coverage interval")
        if self.state in ("complete", "verified_empty"):
            if self.missing or self.complete_from_ms is None or self.attempted_from_ms is None:
                raise ValueError("Missing coverage proof")
        if self.complete_from_ms is not None and (
            self.attempted_from_ms is None or self.complete_from_ms < self.attempted_from_ms
        ):
            raise ValueError("Reconciled interval precedes attempted interval")
        if self.complete_through_ms is not None and (
            self.attempted_ms is None or self.complete_through_ms > self.attempted_ms
        ):
            raise ValueError("Unproven interval")
        return self


class Claim(Record):
    id: ID
    source: ID
    scope: Scope
    origin: ID
    version: ID
    supersedes: ID | None
    status: Literal["original", "amended", "retracted", "conflict"]
    citation: ID
    title: str = Field(min_length=1, max_length=300)
    published_ms: Stamp
    received_ms: Stamp
    available_ms: Stamp
    committed: Stamp
    receipt_position: Stamp
    clock_domain: Literal["UTC"]
    local_committed_by_ms: Stamp | None = None
    precision_ms: Stamp
    uncertainty_ms: Stamp

    @model_validator(mode="after")
    def causal(self):
        if not max(self.published_ms, self.received_ms) <= self.available_ms:
            raise ValueError("Unproven dependencies")
        if self.precision_ms < 1 or self.receipt_position > self.committed:
            raise ValueError("Unproven receipt")
        if self.local_committed_by_ms is not None and self.local_committed_by_ms < self.received_ms:
            raise ValueError("Receipt after commit proof")
        if self.latest_ms > self.scope.cutoff_ms:
            raise ValueError("Claim not yet available")
        if (self.status == "original" and self.supersedes is not None) or (
            self.status == "amended" and self.supersedes is None
        ):
            raise ValueError("Missing or unexpected predecessor")
        if self.supersedes == self.version:
            raise ValueError("Invalid revision")
        return self

    @property
    def latest_ms(self) -> int:
        return max(self.local_committed_by_ms or 0, self.available_ms + self.precision_ms - 1 + self.uncertainty_ms)


class Evidence(Record):
    snapshot: Snapshot
    coverage: tuple[Coverage, ...] = Field(min_length=1)
    claims: tuple[Claim, ...]
    omissions: Stamp = 0

    @model_validator(mode="after")
    def causal(self):
        versions = {}
        for claim in self.claims:
            key = claim.origin, claim.id, claim.version
            if key in versions:
                raise ValueError("Duplicate revision")
            versions[key] = claim
            if claim.scope != self.snapshot.scope or claim.committed > self.snapshot.position:
                raise ValueError("Claim outside committed snapshot")
        for claim in self.claims:
            previous = claim.supersedes
            seen = {claim.version}
            while previous is not None:
                if previous in seen:
                    raise ValueError("Revision cycle")
                seen.add(previous)
                parent = versions.get((claim.origin, claim.id, previous))
                previous = parent.supersedes if parent else None
        if len({row.source for row in self.coverage}) != len(self.coverage):
            raise ValueError("Conflicting coverage rows")
        for row in self.coverage:
            if row.committed > self.snapshot.position:
                raise ValueError("Uncommitted coverage")
            if row.state in ("complete", "verified_empty") and row.complete_through_ms != self.snapshot.scope.cutoff_ms:
                raise ValueError("Interval not proven through cutoff")
            if row.attempted_ms is not None and row.attempted_ms > self.snapshot.scope.cutoff_ms:
                raise ValueError("Coverage outside snapshot")
        sources = {row.source for row in self.coverage if row.state != "verified_empty"}
        if any(claim.source not in sources for claim in self.claims):
            raise ValueError("Missing or contradictory source coverage")
        return self


class Page(Evidence):
    next_cursor: ID | None = None


class CaseKey(Record):
    case_id: ID
    version: Stamp
    portfolio: ID
    review_version: Stamp


class Case(Evidence, CaseKey):
    available_ms: Stamp
    committed: Stamp
    decision: ID
    changed: tuple[ID, ...]
    missing: tuple[ID, ...]
    reasons: tuple[ID, ...]

    @model_validator(mode="after")
    def valid_case(self):
        if self.available_ms > self.snapshot.scope.cutoff_ms or self.committed > self.snapshot.position:
            raise ValueError("Late case")
        if any(c.committed > self.committed or c.latest_ms > self.available_ms for c in self.claims):
            raise ValueError("Case uses a later fact")
        if any(
            r.committed > self.committed or (r.attempted_ms is not None and r.attempted_ms > self.available_ms)
            for r in self.coverage
        ):
            raise ValueError("Case uses later coverage")
        return self


class Problem(Record):
    code: Literal["invalid", "denied", "missing", "stale", "unavailable"]


class Refused(Exception):
    def __init__(self, problem: Problem):
        self.problem = problem


class Reader(Protocol):
    """Obtain principal locally. Bind opaque cursors to the entire request and snapshot."""

    def authorize(
        self, request: Request, scope: Scope, kind: str, identity: str | CaseKey | None, cursor: str | None, limit: int
    ) -> Snapshot:
        """Check local identity, quarantine and cursor binding before retrieving data."""
        ...

    def read(
        self,
        request: Request,
        snapshot: Snapshot,
        kind: str,
        identity: str | CaseKey | None,
        cursor: str | None,
        limit: int,
    ) -> Page | Case: ...

    def valid(self, request: Request, snapshot: Snapshot) -> bool:
        """Revalidate scope, current heads, enabled state, rights and expiration before use."""
        ...


class Expired(Refused):
    def __init__(self):
        super().__init__(Problem(code="stale"))


STATUS = {"invalid": 422, "denied": 403, "missing": 404, "stale": 409, "unavailable": 503}
ERRORS = {code: {"model": Problem} for code in STATUS.values()}


def reject(code):
    raise Refused(Problem(code=code))


def create_app(
    market: Market, profile: str, reader: Reader, clock_ms: Callable[[], int], *, metrics: EvidenceMetrics | None = None
) -> FastAPI:
    """No startup handlers, credentials or permissive fallback. Not mounted in either legacy app."""
    if market not in ("INDIA", "FX") or not profile:
        raise ValueError("Missing market profile")
    api = FastAPI(title=f"{market} evidence", version="2", docs_url=None, redoc_url=None)

    @api.exception_handler(Refused)
    async def refused(request, exc):
        try:
            problem = Problem.model_validate(exc.problem)
        except ValueError:
            problem = Problem(code="unavailable")
        return JSONResponse(
            problem.model_dump(), status_code=STATUS[problem.code], headers={"Cache-Control": "no-store"}
        )

    @api.exception_handler(HTTPError)
    async def http_error(request, exc):
        code = "missing" if exc.status_code == 404 else "denied"
        return await refused(request, Refused(Problem(code=code)))

    @api.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return await refused(request, Refused(Problem(code="invalid")))

    @api.middleware("http")
    async def uncached(request: Request, call_next):
        result = await call_next(request)
        result.headers["Cache-Control"] = "no-store"
        return result

    def load(*args, **kwargs):
        if metrics is None:
            return guarded_read(*args, **kwargs)
        with metrics.measure(market, "reader"):
            try:
                return guarded_read(*args, **kwargs)
            except Refused as exc:
                if isinstance(exc, Expired):
                    metrics.record(market, "expired")
                elif exc.problem.code == "unavailable":
                    metrics.record(market, "unavailable")
                raise

    def guarded_read(request, kind, venue, subject, horizon, cutoff_ms, identity=None, cursor=None, limit=50):
        allowed = {"venue", "subject", "horizon", "cutoff_ms"}
        if kind == "case":
            allowed.update({"version", "portfolio", "review_version"})
        if kind == "events":
            allowed.update({"cursor", "limit"})
        if any(k not in allowed or len(request.query_params.getlist(k)) != 1 for k in request.query_params):
            reject("invalid")
        if (venue == "FX") != (market == "FX"):
            reject("denied")
        try:
            scope = Scope(venue=venue, subject=subject, horizon=horizon, cutoff_ms=cutoff_ms)
        except ValueError:
            reject("invalid")
        try:
            last = 0

            def now():
                nonlocal last
                value = clock_ms()
                if type(value) is not int or not last <= value < 2**63:
                    reject("unavailable")
                last = value
                return value

            if cutoff_ms > now():
                reject("invalid")
            snap = Snapshot.model_validate(reader.authorize(request, scope, kind, identity, cursor, limit))
            if snap.profile != profile or snap.scope != scope:
                reject("denied")

            def guard():
                if reader.valid(request, snap) is not True:
                    reject("stale")
                if now() >= snap.expires_ms:
                    raise Expired()

            guard()
            try:
                raw = reader.read(request, snap, kind, identity, cursor, limit)
            finally:
                guard()
            result = (Case if kind == "case" else Page).model_validate(raw)
            if result.snapshot != snap:
                reject("denied")
            if kind == "case" and (result.version, result.portfolio, result.review_version) != (
                identity.version,
                identity.portfolio,
                identity.review_version,
            ):
                reject("stale")
            if kind == "case" and result.case_id != identity.case_id:
                reject("denied")
            if kind == "event":
                if result.next_cursor is not None:
                    reject("unavailable")
                versions = {(c.origin, c.version) for c in result.claims}
                if any(c.status == "amended" and (c.origin, c.supersedes) not in versions for c in result.claims):
                    reject("unavailable")
                if not result.claims:
                    reject("missing")
                if {item.id for item in result.claims} != {identity}:
                    reject("denied")
            if kind == "coverage" and (result.claims or result.next_cursor):
                reject("denied")
            if len(result.claims) > limit:
                reject("unavailable")
            guard()
            return result
        except Refused:
            raise
        except Exception:
            reject("unavailable")

    @api.get("/v2/news/coverage", response_model=Page, responses=ERRORS)
    def coverage(request: Request, venue: Venue, subject: ID, horizon: Horizon, cutoff_ms: Stamp):
        return load(request, "coverage", venue, subject, horizon, cutoff_ms)

    @api.get("/v2/news/events", response_model=Page, responses=ERRORS)
    def events(
        request: Request,
        venue: Venue,
        subject: ID,
        horizon: Horizon,
        cutoff_ms: Stamp,
        cursor: ID | None = None,
        limit: int = Query(50, ge=1, le=100),
    ):
        return load(request, "events", venue, subject, horizon, cutoff_ms, cursor=cursor, limit=limit)

    @api.get("/v2/news/events/{id}", response_model=Page, responses=ERRORS)
    def event(request: Request, id: ID, venue: Venue, subject: ID, horizon: Horizon, cutoff_ms: Stamp):
        return load(request, "event", venue, subject, horizon, cutoff_ms, identity=id)

    @api.get("/v2/research/cases/{id}/evidence", response_model=Case, responses=ERRORS)
    def case(
        request: Request,
        id: ID,
        venue: Venue,
        subject: ID,
        horizon: Horizon,
        cutoff_ms: Stamp,
        version: Stamp,
        portfolio: ID,
        review_version: Stamp,
    ):
        return load(
            request,
            "case",
            venue,
            subject,
            horizon,
            cutoff_ms,
            identity=CaseKey(case_id=id, version=version, portfolio=portfolio, review_version=review_version),
        )

    return api
