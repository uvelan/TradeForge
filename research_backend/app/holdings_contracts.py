"""Strict local simulation commands. Dates identify sessions, not verified provider clocks."""
from datetime import date
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, field_validator, model_validator

from .markets.company_evidence import Day, Digest, ISIN, Issuer
from .markets.contracts import Input, Instrument

MAX_EVENTS = 2048
Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")]
Key = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
Units = Annotated[int, Field(ge=1, le=10**8)]
Price = Annotated[int, Field(ge=1, le=10**9)]
Amount = Annotated[int, Field(ge=0, le=10**13)]
Horizon = Literal["INVEST", "SWING"]


class Dated(Input):
    key: Key
    day: Day

    @model_validator(mode="after")
    def valid_date(self):
        date.fromisoformat(self.day)
        return self


class Open(Dated):
    kind: Literal["OPEN"]
    inr: Amount
    usd: Amount

    @model_validator(mode="after")
    def funded(self):
        if not self.inr and not self.usd:
            raise ValueError("Provide synthetic starting cash")
        return self


class Advance(Dated):
    kind: Literal["ADVANCE"]


class Signal(Dated, Instrument):
    kind: Literal["SIGNAL"]
    horizon: Horizon
    period: Literal["D1", "W1"]
    isin: ISIN | None = None
    side: Literal["BUY", "SELL"]
    quantity: Units
    limit: Price
    fee: Amount = 0
    stop: Price | None = None
    trail: Price | None = None
    max_sessions: int | None = Field(None, ge=1, le=500)
    review_date: Day | None = None
    financing_per_day: int | None = Field(None, ge=-10**7, le=10**7)

    @model_validator(mode="after")
    def terms(self):
        fx = self.venue=="FX"
        if fx:
            if (self.isin or self.symbol not in ("EURUSD","GBPUSD","AUDUSD","NZDUSD")
                    or self.horizon!="SWING" or self.quantity%1000):
                raise ValueError("Unsupported carry or quantity")
        elif not self.isin:
            raise ValueError("Bind the cash listing")
        if self.review_date and date.fromisoformat(self.review_date) <= date.fromisoformat(self.day):
            raise ValueError("Review must follow the decision")
        if self.side=="SELL" or self.horizon=="INVEST":
            if any(x is not None for x in (self.max_sessions,self.stop,self.trail,self.financing_per_day)):
                raise ValueError("Unexpected swing terms")
            if self.side=="BUY" and not self.review_date or self.side=="SELL" and self.review_date:
                raise ValueError("Set a review day only for a purchase")
        elif not self.stop or self.stop>=self.limit or not self.max_sessions:
            raise ValueError("Swing purchases require a lower protective stop and holding limit")
        if (self.financing_per_day is not None) != (fx and self.side=="BUY"):
            raise ValueError("Daily financing must be explicit for simulated FX carry only")
        return self


class Session(Dated, Instrument):
    kind: Literal["SESSION"]
    open: Price
    high: Price
    low: Price
    close: Price
    ask: Price | None = None
    exit_fee: Amount = 0
    event_risk: bool = False
    adjusted_close: Price | None = None

    @model_validator(mode="after")
    def raw(self):
        if not (self.low <= min(self.open,self.close) <= max(self.open,self.close) <= self.high):
            raise ValueError("Invalid session range")
        if (self.ask is not None) != (self.venue=="FX") or self.ask and self.ask < self.open:
            raise ValueError("FX requires the matching executable opening ask")
        return self


class Cancel(Dated, Instrument):
    kind: Literal["CANCEL"]
    horizon: Horizon


class Convert(Dated):
    kind: Literal["CONVERT"]
    source: Literal["INR","USD"]
    amount: int = Field(ge=1,le=10**13)
    rate_num: Price
    rate_den: Price
    fee: Amount = 0


class Company(Dated, Instrument):
    kind: Literal["COMPANY"]
    venue: Literal["NSE","BSE"]
    issuer_id: Issuer
    receipt: Digest


class Action(Dated, Instrument):
    kind: Literal["ACTION"]
    venue: Literal["NSE","BSE"]
    action_id: Key
    action: Literal["SPLIT","BONUS","DIVIDEND","RIGHTS","MERGER","SYMBOL_CHANGE","DELISTED"]
    ex_date: Day
    replaces: Digest | None = None
    record_date: Day | None = None
    payment_date: Day | None = None
    old_units: Units | None = None
    new_units: Units | None = None
    price_paise: Price | None = None
    cash_paise: Price | None = None
    target_isin: ISIN | None = None
    new_symbol: str | None = Field(None, pattern=r"^[A-Z0-9][A-Z0-9&.-]{0,19}$")

    @model_validator(mode="after")
    def terms(self):
        dates = [date.fromisoformat(x) for x in (self.ex_date,self.record_date,self.payment_date) if x]
        if dates != sorted(dates) or self.ex_date > self.day:
            raise ValueError("Invalid action dates")
        ratio = {"old_units","new_units"}
        terms = {"DIVIDEND":{"cash_paise"}, "BONUS":ratio, "SPLIT":ratio,
                 "RIGHTS":ratio|{"price_paise"}, "MERGER":ratio|{"target_isin"},
                 "SYMBOL_CHANGE":{"new_symbol"}, "DELISTED":set()}
        supplied = {k for k in (*ratio,"price_paise","cash_paise","target_isin","new_symbol")
                    if getattr(self,k) is not None}
        if supplied != terms[self.action] or (self.action=="DIVIDEND" and not self.payment_date):
            raise ValueError("Incomplete or conflicting action terms")
        if self.action=="SPLIT" and self.old_units==self.new_units or self.new_symbol==self.symbol:
            raise ValueError("No change")
        return self


Event = Annotated[Open | Advance | Signal | Session | Cancel | Convert | Company | Action,
                  Field(discriminator="kind")]
EVENT = TypeAdapter(Event)


class Request(Input):
    portfolio: Name
    expected_head: Digest | None
    consent: bool

    @field_validator("portfolio", mode="before")
    @classmethod
    def raw_name(cls, value):
        if not isinstance(value,str) or value.strip()!=value:
            raise ValueError("Use the exact simulation name")
        return value

    @model_validator(mode="after")
    def approved(self):
        if not self.consent:
            raise ValueError("Explicit paper-only consent required")
        return self


class Apply(Request):
    event: Event

    @model_validator(mode="after")
    def separate(self):
        if self.portfolio.lower()=="practice":
            raise ValueError("Choose an independent simulation name")
        return self


class Example(Request):
    portfolio: Literal["practice"] = "practice"
    through: int = Field(ge=1,le=MAX_EVENTS)
