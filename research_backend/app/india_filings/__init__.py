"""Read-only interpretation of permitted, already extracted and cited Indian documents."""

import re
from collections.abc import Callable
from decimal import Decimal
from typing import Literal

from pydantic import Field

from ..contracts_v2 import ID, Record, Stamp
from ..india_news.read import NewsView
from ..india_workspace import Positive

Unit = Literal["INR", "lakh", "crore", "लाख", "करोड़"]
Status = Literal["preferred", "signed", "reported", "none"]


def paise(text: str, unit: Unit) -> int:
    """Keep signs and exact decimal units. Reject OCR substitutions and sub-paise amounts."""
    scale = {"INR": 100, "lakh": 10**7, "लाख": 10**7, "crore": 10**9, "करोड़": 10**9}
    token = text.strip().translate(str.maketrans("०१२३४५६७८९−", "0123456789-"))
    negative = token.startswith("(") and token.endswith(")")
    if negative:
        token = token[1:-1].strip()
    token = token.removeprefix("₹").strip()
    if (
        not re.fullmatch(r"[+-]?(?:[0-9]{1,19}|[0-9]{1,2}(?:,[0-9]{2})*,[0-9]{3})(?:\.[0-9]{1,9})?", token)
        or (negative and token[0] in "+-")
        or len(token) > 32
    ):
        raise ValueError("Unverified amount")
    value = Decimal(token.replace(",", "")) * scale[unit]
    if abs(value) >= 2**63 or value != int(value):
        raise ValueError("Unrepresentable paise")
    return -int(value) if negative else int(value)


class Document(Record):
    origin: ID
    item: ID
    version: ID
    citation: ID
    content_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    kind: Literal["filing", "regulator", "transcript", "news", "issuer"]
    language: Literal["hi", "en", "mixed"]
    period: ID
    basis: Literal["standalone", "consolidated"]
    metric: ID
    value: str | None = Field(max_length=40)
    unit: Unit
    quality_verified: bool
    signed: bool
    stage: Status
    verified_ms: Stamp
    committed: Positive


class Interpretation(Record):
    horizon: Literal["intraday", "swing", "ownership"]
    status: Literal["unavailable", "disputed", "unconfirmed", "confirmed", "reported"]
    reason: ID
    citations: tuple[ID, ...]
    amounts: tuple[tuple[ID, ID, ID, int], ...]
    booked_revenue: Literal[False] = False


def interpret(
    view: NewsView, documents: tuple[Document, ...], *, current: Callable[[], NewsView], now_ms: int
) -> Interpretation:
    """The caller reprojects live grants. An interpretation is evidence, never a booked order or revenue."""
    view = NewsView.model_validate(view)
    snap = view.evidence.snapshot
    scope = snap.scope
    if (
        scope.venue == "FX"
        or type(now_ms) is not int
        or not scope.cutoff_ms <= now_ms < min(snap.expires_ms, view.window.expires_ms)
        or current() != view
    ):
        raise PermissionError("Stale evidence")

    def result(status, reason, refs=(), amounts=()):
        if current() != view:
            raise PermissionError("Evidence withdrawn")
        return Interpretation(
            horizon=scope.horizon, status=status, reason=reason, citations=tuple(sorted(refs)), amounts=tuple(amounts)
        )

    if (
        not documents
        or view.conflicts
        or any(c.state not in ("complete", "verified_empty") for c in view.evidence.coverage)
    ):
        return result("unavailable", "coverage")
    claims = {(c.origin, c.id, c.version, c.citation): c for c in view.evidence.claims}
    proofs = {(p.origin, p.item, p.version, p.citation): p for p in view.proofs}
    if len(proofs) != len(view.proofs):
        return result("unavailable", "ambiguous-source")
    facts, refs, stages = {}, set(), set()
    for raw in documents:
        d = Document.model_validate(raw)
        identity = (d.origin, d.item, d.version, d.citation)
        c = claims.get(identity)
        proof = proofs.get(identity)
        if (
            not c
            or not proof
            or proof.source != c.source
            or proof.content_sha256 != d.content_sha256
            or proof.document_kind != d.kind
            or d.kind in ("filing", "regulator", "issuer")
            and not proof.primary
            or c.title == "Link only"
            or not d.quality_verified
            or not c.latest_ms <= d.verified_ms <= scope.cutoff_ms
            or not c.committed <= d.committed <= snap.position
        ):
            return result("unavailable", "unverified")
        refs.add(d.citation)
        if d.kind in ("filing", "regulator", "issuer"):
            if d.stage == "preferred" or (d.stage == "signed" and d.signed):
                stages.add(d.stage)
        if d.value is not None:
            key = (d.period, d.basis, d.metric)
            try:
                amount = paise(d.value, d.unit)
            except ValueError:
                return result("unavailable", "amount")
            if facts.setdefault(key, amount) != amount:
                return result("disputed", "amount-conflict", refs)
    if len(stages) > 1:
        return result("disputed", "order-conflict", refs)
    values = tuple((*k, v) for k, v in sorted(facts.items()))
    if "signed" in stages:
        return result("confirmed", "review-margins", refs, values)
    if stages or any(d.stage != "none" for d in documents):
        reason = {"intraday": "unconfirmed-catalyst", "swing": "await-award", "ownership": "unchanged-thesis"}
        return result("unconfirmed", reason[scope.horizon], refs, values)
    return result("reported", "reported-facts", refs, values)
