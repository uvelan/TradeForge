"""Trusted local event inbox. The browser cannot invent a transition or submit an order."""
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import Field

from . import event_mobile, event_store
from .markets.contracts import Input
from .markets.instrument_registry import RegistryRoute

router = APIRouter(prefix="/events", route_class=RegistryRoute)
router.include_router(event_mobile.router)


class Token(Input):
    token: str = Field(pattern="^[a-f0-9]{32}$")


class Result(Token):
    success: bool
    reason: Literal["PERMISSION_DENIED","UNAVAILABLE","DELIVERY_FAILED"] | None = None


@router.get("")
def timeline(after: int = Query(0,ge=0,le=2**53-1), limit: int = Query(50,ge=1,le=100),
             through: int | None = Query(None,ge=0,le=2**53-1), recent: bool = False):
    if recent and through is None:
        through_latest = event_store.page(limit=1)["latest"]
        return event_store.page(max(0,through_latest-limit),limit,through_latest)
    page = event_store.page(after,limit,through)
    if through is not None:
        # A later delivery attempt was unknowable at the historical transition.
        for item in page["items"]:
            item["deliveries"] = []
    return page


@router.get("/preferences")
def preferences():
    return event_store.get_preferences()


@router.post("/preferences")
def save(req: event_store.Preferences):
    return event_store.save_preferences(req)


@router.post("/desktop/next")
def claim():
    return event_store.claim("DESKTOP")


@router.post("/desktop/verify")
def verify(req: Token):
    return {"valid":event_store.valid("DESKTOP", req.token)}


@router.post("/desktop/complete")
def complete(req: Result):
    return event_store.complete("DESKTOP",req.token,req.success,req.reason)
