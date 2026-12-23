"""Strict, offline evidence for Indian issuers. No account or price adjustments."""
from datetime import date, datetime
import re
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .contracts import Input, IST

Issuer = Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9._-]{2,39}$")]
Key = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
ISIN = Annotated[str, Field(pattern=r"^IN[A-Z0-9]{9}[0-9]$")]
Venue = Literal["NSE", "BSE"]
Day = Annotated[str, Field(pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}$")]
Label = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 &.,()/_+-]{0,63}$")]
Quantity = Annotated[int, Field(ge=1, le=10**8)]
Paise = Annotated[int, Field(ge=1, le=2**53 - 1)]
Metric = Literal["revenue", "net_income", "operating_cash_flow", "capex", "debt", "cash", "equity", "ebitda"]
Amount = Annotated[int, Field(ge=-(2**53 - 1), le=2**53 - 1)]


def public_reference(value):
    """Validate the shape of an operator citation. Never resolve or request it."""
    match = re.fullmatch(r"https://([a-zA-Z0-9.-]+)(/[a-zA-Z0-9/_.~()+,-]*)?", value)
    if not match:
        return False
    host = match[1].lower().split(".")
    path = (match[2] or "/").lower().split("/")
    sensitive = {".", "..", "password", "token", "access-token", "access_token", "bearer",
                 "apikey", "api_key", "api-key", "auth", "secret", "session"}
    return (len(host) >= 2 and bool(re.fullmatch("[a-z]{2,63}", host[-1]))
            and host[-1] not in {"localhost", "local", "internal", "lan"}
            and all(re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in host)
            and not sensitive.intersection(path))


class Evidence(Input):
    key: Key
    replaces: Digest | None = None
    source: str = Field(max_length=512)
    published: str = Field(pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,3})?(Z|[+-][0-9]{2}:[0-9]{2})$")

    @model_validator(mode="after")
    def provenance(self):
        # Plain public HTTPS references only. Never fetch them or accept credentials,
        # fragments, encoded separators, query strings or local/numbered hosts.
        if not public_reference(self.source):
            raise ValueError("Expected a public reference")
        parsed = datetime.fromisoformat(self.published)
        if not self.published.endswith("Z") and int(self.published[-2:]) >= 60:
            raise ValueError("Invalid timezone")
        self.published = parsed.isoformat(timespec="milliseconds")
        return self


class Interval(Evidence):
    start: Day
    end: Day | None = None

    @model_validator(mode="after")
    def dates(self):
        first = date.fromisoformat(self.start)
        if self.end and date.fromisoformat(self.end) <= first:
            raise ValueError("Invalid effective interval")
        return self


class Listing(Interval):
    kind: Literal["LISTING"]
    venue: Venue
    symbol: str = Field(pattern=r"^[A-Z0-9][A-Z0-9&.-]{0,19}$")
    isin: ISIN
    listings_id: Digest | None = None
    end_reason: Literal["DELISTED", "SYMBOL_CHANGE", "ISIN_CHANGE", "MERGER", "OTHER"] | None = None

    @model_validator(mode="after")
    def ending(self):
        if bool(self.end) != bool(self.end_reason):
            raise ValueError("Supply an end date with its reason")
        return self


class Membership(Interval):
    kind: Literal["MEMBERSHIP"]
    index: Label
    venue: Venue
    isin: ISIN


class Suspension(Interval):
    """A full-session trading suspension for one listed security and exchange."""
    kind: Literal["SUSPENSION"]
    venue: Venue
    isin: ISIN


class Sector(Interval):
    kind: Literal["SECTOR"]
    sector: Label


class Filing(Evidence):
    kind: Literal["FILING"]
    period: Day
    frequency: Literal["ANNUAL", "QUARTERLY"]
    scope: Literal["STANDALONE", "CONSOLIDATED"]
    currency: Literal["INR"]
    unit: Literal["PAISE"]
    values: dict[Metric, Amount | None] = Field(min_length=1)

    @model_validator(mode="after")
    def reporting(self):
        if date.fromisoformat(self.period) > datetime.fromisoformat(self.published).astimezone(IST).date():
            raise ValueError("Filing precedes reporting period")
        if not any(v is not None for v in self.values.values()):
            raise ValueError("No statement values supplied")
        return self


class Action(Evidence):
    kind: Literal["ACTION"]
    action: Literal["SPLIT", "BONUS", "DIVIDEND", "RIGHTS", "MERGER"]
    isin: ISIN
    ex_date: Day
    record_date: Day | None = None
    payment_date: Day | None = None
    old_units: Quantity | None = None
    new_units: Quantity | None = None
    cash_paise: Paise | None = None
    price_paise: Paise | None = None
    target_isin: ISIN | None = None

    @model_validator(mode="after")
    def terms(self):
        dates = [date.fromisoformat(d) for d in (self.ex_date, self.record_date, self.payment_date) if d]
        if dates != sorted(dates):
            raise ValueError("Invalid action dates")
        ratio = {"old_units", "new_units"}
        required = {"DIVIDEND": {"cash_paise"}, "BONUS": ratio, "SPLIT": ratio,
                    "RIGHTS": ratio | {"price_paise"}, "MERGER": ratio | {"target_isin"}}
        supplied = {k for k in (*ratio, "price_paise", "cash_paise", "target_isin") if getattr(self, k) is not None}
        if supplied != required[self.action] or self.target_isin == self.isin:
            raise ValueError("Invalid action terms")
        if self.action == "SPLIT" and self.new_units == self.old_units:
            raise ValueError("Split has no effect")
        return self


Record = Annotated[Listing | Membership | Suspension | Sector | Filing | Action, Field(discriminator="kind")]


class Batch(Input):
    issuer_id: Issuer
    permitted: bool
    records: list[Record] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def confirmation(self):
        if not self.permitted or len({r.key for r in self.records}) != len(self.records):
            raise ValueError("Confirm permission and supply one version per key")
        return self
