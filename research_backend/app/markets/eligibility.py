"""Hypothetical quote checks. This module cannot authorize a fill or contact a broker."""
from datetime import date
from typing import Literal

from fastapi import APIRouter
from pydantic import Field, model_validator

from .. import db
from . import instrument_registry as registry, providers
from .contracts import Input, check

router = APIRouter(prefix="/instruments", route_class=registry.RegistryRoute)
MAX_AGE_MS = 10_000


class Quote(Input):
    identity: registry.Key
    provider: registry.Provider
    provider_symbol: registry.Alias
    mapping_version: registry.Key
    observed_ms: int = Field(ge=0, le=2**53 - 1)
    received_ms: int = Field(ge=0, le=2**53 - 1)
    bid: int = Field(ge=0, le=10**12)
    ask: int = Field(ge=0, le=10**12)
    transport: Literal["CONNECTED", "OFFLINE", "GAP"]


class Preview(Input):
    registry_id: registry.Key
    at_ms: int = Field(ge=0, le=2**53 - 1)
    quotes: list[Quote] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def unique(self):
        if len(set(q.identity for q in self.quotes)) != len(self.quotes):
            raise ValueError("Use one quote per instrument")
        return self


def evaluate(entry, quote, at, registered, current, calendar_digest):
    reasons = list(entry["reasons"])
    if not current:
        reasons.append("REGISTRY_REPLACED")
    if entry["calendar"]["digest"] != calendar_digest:
        reasons.append("CALENDAR_CHANGED")
    if at < registered:
        reasons.append("NOT_YET_REGISTERED")
    segment = next(((a, b) for a, b in entry["calendar"]["segments"] if a <= at < b), None)
    if segment is None:
        reasons.append("OUTSIDE_SESSION")
    age = None
    if not quote:
        reasons.append("NO_QUOTE")
    else:
        if any(getattr(quote, field) != entry[field] for field in (
                "identity", "provider", "provider_symbol", "mapping_version")):
            reasons.append("MAPPING_CHANGED")
        if quote.transport != "CONNECTED":
            reasons.append("TRANSPORT_UNAVAILABLE")
        if not registered <= quote.observed_ms <= quote.received_ms <= at:
            reasons.append("INVALID_CLOCK")
        elif segment and quote.observed_ms < segment[0]:
            reasons.append("OUTSIDE_SESSION")
        else:
            age = at - quote.observed_ms
            if age > MAX_AGE_MS:
                reasons.append("STALE")
        if not 0 < quote.bid <= quote.ask:
            reasons.append("INVALID_BOOK")
        elif quote.bid % entry["tick_size"] or quote.ask % entry["tick_size"]:
            reasons.append("OFF_TICK")
    return dict(identity=entry["identity"], venue=entry["venue"], symbol=entry["symbol"],
                status="BLOCKED" if reasons else "PAPER_CANDIDATE", reasons=reasons, age_ms=age)


@router.post("/eligibility")
def preview(req: Preview):
    quotes = {q.identity: q for q in req.quotes}
    with db.transaction() as conn:
        conn.execute("BEGIN")
        check(req.at_ms <= providers.now(), "Future evaluation time", 422)
        saved = registry.read(conn, req.registry_id)
        check(quotes.keys() <= {v["identity"] for v in saved["instruments"]},
              "Quote identity does not belong to this registry", 409)
        current = registry.current_id(conn, saved["day"]) == req.registry_id
        day = date.fromisoformat(saved["day"])
        results = []
        for entry in saved["instruments"]:
            declared = registry.Declaration.model_validate(
                {k: entry[k] for k in registry.Declaration.model_fields})
            effective = registry.snapshot(conn, declared, day)
            results.append(evaluate(entry, quotes.get(entry["identity"]), req.at_ms,
                                    saved["created_ms"], current, effective["digest"]))
    return dict(registry_id=req.registry_id, at_ms=req.at_ms, results=results, order_authority=False,
                evidence="HYPOTHETICAL", verified_observation=False)
