"""Versioned, research-only records. The v1 study and stored reports stay unchanged."""

from typing import Literal

from pydantic import Field, model_validator

from .company_evidence import Day, Digest, ISIN, Issuer, Venue
from .contracts import Input, digest, valid_symbol
from .research_lab import Study


class CoverageQuery(Input):
    """Request an inventory, independent of portfolio sizing or trade eligibility."""

    venue: Venue
    provider: Literal["KITE_NSE", "KITE_BSE", "UPSTOX", "YAHOO", "PUBLIC_NSE_COMMUNITY"]
    start: Day
    end: Day
    symbols: list[str] = Field(min_length=1, max_length=50)
    clock: Literal["RECEIVED", "PUBLISHED"] = "RECEIVED"

    @model_validator(mode="after")
    def scope(self):
        Study.model_validate(self.model_dump(exclude={"clock"}))
        self.symbols.sort()
        return self


class ResearchResult(Input):
    version: Literal["cash-research-v2"] = "cash-research-v2"
    order_authority: Literal[False] = False
    promotion: Literal["BLOCKED"] = "BLOCKED"

    def fingerprint(self):
        return digest(self.model_dump())


class CoverageRow(Input):
    day: Day
    symbol: str
    status: Literal["COMPLETE", "PARTIAL", "MISSING", "DISPUTED", "INELIGIBLE", "UNKNOWN_CALENDAR"]
    reason: str
    expected: int | None
    observed: int | None
    calendar_id: Digest | None
    gaps: list[list[int]] = Field(default_factory=list)
    session: Digest | None = None
    revisions: list[Digest] = Field(default_factory=list)
    issuer: Issuer | None = None
    isin: ISIN | None = None
    evidence: list[Digest] = Field(default_factory=list)
    sector: str | None = None
    indices: list[str] = Field(default_factory=list)
    actions: list[list[str]] = Field(default_factory=list)
    strict_blockers: list[str] = Field(default_factory=list)


class CoverageReport(ResearchResult):
    query: CoverageQuery
    counts: dict[str, int]
    rows: list[CoverageRow]


class Decision(ResearchResult):
    """No settlement or future-session quality fields enter the decision hash."""

    venue: Venue
    symbol: str
    provider_revision: Digest
    definition: str = Field(min_length=1, max_length=80)
    clock: Literal["RECEIVED", "PUBLISHED"]
    cutoff_ms: int = Field(gt=0)
    available_ms: int = Field(gt=0)
    feature_digest: Digest
    side: Literal["BUY", "SELL"] | None
    reason: str | None = Field(default=None, min_length=1, max_length=160)

    @model_validator(mode="after")
    def causal(self):
        if not valid_symbol(self.venue, self.symbol) or self.available_ms > self.cutoff_ms:
            raise ValueError("Invalid symbol or input unavailable at decision time")
        if self.side is None and self.reason is None:
            raise ValueError("An abstention requires a reason")
        return self


class Outcome(ResearchResult):
    decision_id: Digest
    status: Literal["SETTLED", "UNRESOLVED"]
    net_paise: int | None
    reason: str | None = Field(default=None, min_length=1, max_length=160)

    @model_validator(mode="after")
    def priced(self):
        if self.status == "UNRESOLVED":
            if self.net_paise is not None or not self.reason:
                raise ValueError("An unresolved outcome needs a reason and no price")
        elif self.net_paise is None:
            raise ValueError("Settlement needs a priced outcome")
        return self
