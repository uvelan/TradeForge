"""Separate, unmounted ownership client boundary. An operator must supply authenticated readers."""

from collections.abc import Callable
from typing import Protocol

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from tradeforge.review_journal import ReviewConflict

from ..review_v2 import Intent, Receipt, bindings
from . import Panel


class Journal(Protocol):
    def current(self, request: Request) -> tuple[Panel, ...]: ...
    def valid(self, request: Request, panel: Panel) -> bool: ...
    def submit(self, request: Request, intent: Intent) -> Receipt: ...


def build(journal: Journal, clock: Callable[[], int], *, origin: str):
    if not origin or origin == "null":
        raise ValueError("Trusted client required")
    api = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    def denied(status=403):
        return JSONResponse({"code": "refresh"}, status_code=status, headers={"Cache-Control": "no-store"})

    @api.middleware("http")
    async def private(request, call_next):
        if request.query_params or request.headers.get("origin", origin) != origin:
            return denied()
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @api.get("/v2/ownership/cases", response_model=tuple[Panel, ...])
    def cases(request: Request):
        try:
            rows = tuple(map(Panel.model_validate, journal.current(request)))
            keys = set()
            for p in rows:
                c = p.case
                s = c.snapshot
                key = c.portfolio, c.case_id
                if (
                    s.scope.horizon != "ownership"
                    or s.scope.subject != p.issuer
                    or c.decision != p.queue
                    or p.vector != bindings(c)[1]
                    or key in keys
                    or journal.valid(request, p) is not True
                ):
                    return denied()
                keys.add(key)
            now = clock()
            if type(now) != int or any(
                not p.case.snapshot.scope.cutoff_ms <= now < p.case.snapshot.expires_ms for p in rows
            ):
                return denied()
            return rows
        except Exception:
            return denied()

    @api.post("/v2/ownership/reviews", response_model=Receipt)
    async def review(request: Request):
        if request.headers.getlist("origin") != [origin] or request.headers.get("content-type") != "application/json":
            return denied()
        try:
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > 4096:
                    return denied(413)
                body.extend(chunk)
            intent = Intent.model_validate_json(bytes(body))
            if intent.scope.horizon != "ownership":
                return denied()
            from starlette.concurrency import run_in_threadpool

            result = Receipt.model_validate(await run_in_threadpool(journal.submit, request, intent))
            if (result.key, result.decision, result.review_version) != (
                intent.key,
                intent.decision,
                intent.review_version + 1,
            ):
                return denied(409)
            return result
        except ReviewConflict:
            return denied(409)
        except Exception:
            return denied()

    return api


def bind_review(panel: Panel, publication):
    """Narrow an existing per-case journal grant, never expand its rights or lease."""
    from ..evidence_reader_v2 import Publication, current_case

    p = Panel.model_validate(panel)
    source = Publication.model_validate(publication)
    grant = source.grant
    snap = p.case.snapshot
    if (
        not grant.enabled
        or not grant.reconciled
        or "case" not in grant.operations
        or snap.expires_ms > grant.snapshot.expires_ms
        or snap != grant.snapshot.model_copy(update={"expires_ms": snap.expires_ms})
        or p.vector != bindings(p.case)[1]
        or not current_case(p.case, source.evidence)
    ):
        raise PermissionError("Invalid review binding")
    return Publication(
        grant=grant.model_copy(update={"snapshot": snap}),
        evidence=source.evidence.model_copy(update={"snapshot": snap}),
        cases=(p.case,),
    )


def journal_cut(panel, grant, view):
    """Use the same authorised news view, including superseded inputs for lineage checks only."""
    from ..evidence_reader_v2 import Publication
    from ..india_news.read import NewsView

    view = NewsView.model_validate(view)
    if view.retractions or view.conflicts or panel.case.claims != view.evidence.claims:
        raise PermissionError("Changed news basis")
    keys = {(c.origin, c.id) for c in view.evidence.claims}
    chain = tuple(c for c in view.history if (c.origin, c.id) in keys)
    evidence = view.evidence.model_copy(update={"claims": chain})
    return bind_review(panel, Publication(grant=grant, evidence=evidence))
