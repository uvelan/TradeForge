"""Explicit disabled profiles. Legacy lifespan remains owned by its original entrypoint."""

from collections.abc import Callable
from threading import BoundedSemaphore
from typing import Literal

from fastapi import FastAPI
from pydantic import Field
from starlette.responses import JSONResponse

from ..contracts_v2 import ID, Market, Reader, Record, create_app


class Profile(Record):
    market: Market
    name: ID
    concurrency: int = Field(default=1, ge=1, le=4)
    jobs: Literal["off"] = "off"


class Admission:
    """One bounded pool per instance, held through the final response byte."""

    def __init__(self, app, slots):
        self.app = app
        self.pool = BoundedSemaphore(slots)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        if (
            scope["method"] != "GET"
            or headers.get(b"content-length", b"0") != b"0"
            or b"transfer-encoding" in headers
            or len(scope["query_string"]) > 4096
        ):
            code = 400
        elif not self.pool.acquire(blocking=False):
            code = 429
        else:
            try:
                return await self.app(scope, receive, send)
            finally:
                self.pool.release()
        await JSONResponse(
            {"code": "invalid" if code == 400 else "busy"}, status_code=code, headers={"Cache-Control": "no-store"}
        )(scope, receive, send)


def build(profile: Profile, open_reader: Callable[[Profile], Reader], clock_ms: Callable[[], int]) -> FastAPI:
    config = Profile.model_validate(profile)
    api = create_app(config.market, config.name, open_reader(config), clock_ms)
    api.add_middleware(Admission, slots=config.concurrency)

    @api.get("/v2/health")
    def health():
        # Liveness never asserts data freshness or trading readiness.
        return {"market": config.market, "mode": "read-only", "jobs": config.jobs}

    return api
