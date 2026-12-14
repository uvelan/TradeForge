"""Fixed-point prices and civil trading days for cash equities and FX."""

import hashlib
import json
import re
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

IST = timezone(timedelta(hours=5, minutes=30))
FX = ("EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCHF", "USDCAD", "NZDUSD")
Venue = Literal["NSE", "FX"]
MarketSide = Literal["BUY", "SELL"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


def check(ok, message, status=422):
    if not ok:
        raise HTTPException(status, message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def valid_symbol(venue, symbol):
    if venue == "FX":
        return symbol in FX
    return bool(re.fullmatch(r"[A-Z0-9][A-Z0-9&.-]{0,19}", symbol))


class Instrument(Input):
    venue: Venue
    symbol: str

    @model_validator(mode="after")
    def valid(self):
        if not valid_symbol(self.venue, self.symbol):
            raise ValueError("Choose an exact supported instrument")
        return self

    @property
    def scale(self):
        return 100 if self.venue == "NSE" else (1000 if self.symbol.endswith("JPY") else 100000)

    @property
    def currency(self):
        return "INR" if self.venue == "NSE" else self.symbol[-3:]

    @property
    def zone(self):
        return IST if self.venue == "NSE" else UTC


class Selection(Input):
    venue: Venue
    symbols: list[str] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def validate_names(self):
        if len(set(self.symbols)) != len(self.symbols) or not all(
            valid_symbol(self.venue, s) for s in self.symbols
        ):
            raise ValueError("Use distinct supported instruments")
        return self


class Session(Instrument):
    day: str = Field(pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}$")

    @property
    def bounds(self):
        try:
            d = date.fromisoformat(self.day)
        except ValueError as exc:
            raise HTTPException(422, "Invalid session date") from exc
        check(d <= datetime.now(self.zone).date(), "Future session")
        if self.venue == "NSE":
            check(d.weekday() < 5, "Only standard weekday cash sessions are supported")
            start = datetime.combine(d, time(9, 15), IST)
            return start, start + timedelta(minutes=375)
        start = datetime.combine(d, time(), UTC)
        return start, start + timedelta(days=1)


def units(value, scale, *, zero=False):
    try:
        raw = Decimal(str(value))
    except (ValueError, InvalidOperation) as exc:
        raise HTTPException(422, "Invalid market number") from exc
    check(raw.is_finite() and len(raw.as_tuple().digits) <= 21
          and -18 <= raw.as_tuple().exponent <= 18, "Invalid market precision")
    scaled = raw * scale
    check(scaled == scaled.to_integral_value() and (0 if zero else 1) <= scaled <= 10**12,
          "Invalid amount or off-grid price")
    return int(scaled)


def timestamp(value, zone=None):
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            check(zone is not None, "An explicit UTC offset is required")
            dt = dt.replace(tzinfo=zone)
        check(2000 <= dt.year < 2100, "Timestamp outside supported range")
        return int(dt.timestamp()) * 1000 + dt.microsecond // 1000
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(422, "Invalid market timestamp") from exc
