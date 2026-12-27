"""Read-only India paper dashboard. Only local simulation receipts are exposed."""
import json
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, model_validator

from . import config
from .markets.contracts import IST

ROOT = config.MARKET_DIR / "india-paper"
router = APIRouter()


class Receipt(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)


class Model(Receipt):
    model_format: Literal["xgboost-ubj-v1"] | None = None
    sha256: str
    id: str
    unit: Literal["bps", "probability"]
    threshold: float
    audit_bps: float | None
    audit_end: str


class Trade(Receipt):
    symbol: str
    score: float
    opened_ms: int
    closed_ms: int | None
    buy: int
    sell: int | None
    mark: int | None
    mark_ms: int | None
    mark_until_ms: int | None = None
    fees: int | None
    realized: int | None
    floating: int | None
    exposure: Literal["OPEN", "UNVERIFIED", "CLOSED"] | None = None
    valuation: Literal["UNPRICED", "MARKED", "REALIZED"] | None = None
    session: str | None = None

    @model_validator(mode="after")
    def validate_trade(self):
        session = str(datetime.fromtimestamp(self.opened_ms/1000, IST).date())
        closed = self.closed_ms is not None
        if (self.buy <= 0 or self.session not in (None, session)
                or (closed and (self.closed_ms <= self.opened_ms
                    or str(datetime.fromtimestamp(self.closed_ms/1000, IST).date()) != session))
                or (self.exposure is not None and (self.exposure == "CLOSED") != closed)
                or (closed and (self.floating is not None or self.mark is not None))
                or (not closed and self.realized is not None)
                or (self.sell is None) != (self.realized is None)
                or (self.mark is None) != (self.floating is None)):
            raise ValueError("Inconsistent position")
        expected = "REALIZED" if self.realized is not None else "MARKED" if self.floating is not None else "UNPRICED"
        price = self.sell if closed else self.mark
        if (self.valuation not in (None, expected)
                or (expected == "UNPRICED" and (self.fees is not None or (closed and self.exposure != "CLOSED")))
                or (self.exposure == "UNVERIFIED" and expected != "UNPRICED")
                or (price is not None and (price <= 0 or self.fees is None or self.fees < 0
                    or price-self.buy-self.fees != (self.realized if closed else self.floating)))):
            raise ValueError("Inconsistent valuation")
        self.session = session
        self.exposure = self.exposure or ("CLOSED" if closed else "OPEN")
        self.valuation = expected
        return self


class Book(Receipt):
    venue: Literal["NSE", "BSE"]
    day: str
    model: Model
    trades: list[Trade]
    scored: int
    signals: int
    pending: int
    blocked: int
    last_scan: int | None
    realized: int
    floating: int | None
    reserved: int | None = None
    closed_unpriced: int | None = None
    complete: bool | None = None

    @model_validator(mode="after")
    def validate_totals(self):
        unknown = [t for t in self.trades if t.valuation == "UNPRICED"]
        active = [t for t in self.trades if t.exposure != "CLOSED"]
        unpriced = sum(t.exposure == "CLOSED" for t in unknown)
        reserve = sum(t.buy for t in self.trades if t.realized is None)
        floating = None if any(t.floating is None for t in active) else sum(t.floating for t in active)
        if (len({(t.symbol, t.opened_ms) for t in self.trades}) != len(self.trades)
                or self.realized != sum(t.realized for t in self.trades if t.realized is not None)
                or self.floating != floating or self.reserved not in (None, reserve)
                or self.complete not in (None, not unknown) or self.closed_unpriced not in (None, unpriced)
                or (unpriced and self.complete is None)
                or any(t.session != self.day for t in active)
                or any(t.session > self.day for t in self.trades)):
            raise ValueError("Inconsistent paper totals")
        self.reserved, self.complete, self.closed_unpriced = reserve, not unknown, unpriced
        return self


class Snapshot(Receipt):
    venue: Literal["NSE", "BSE"]
    provider: Literal["UPSTOX"]
    currency: Literal["INR"]
    paper_only: bool
    order_authority: bool
    status: str
    updated_ms: int
    ready: int
    instruments: int
    model_sha256: str
    live: Book


def validated_replay(data, venue, model):
    """A replay is optional. Only publish finite, settled rows from the pinned model."""
    if data is None:
        return None
    try:
        record = Book.model_validate(data)
        if (record.venue == venue and record.model == Model.model_validate(model)
                and all(t.realized is not None and t.session == record.day for t in record.trades)):
            return record.model_dump()
    except (ValueError, OverflowError, OSError):
        pass
    return None


@router.get("/india-paper/{venue}")
def snapshot(venue: Literal["NSE", "BSE"], response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        data = json.loads((ROOT / (venue + ".json")).read_bytes())
        result = Snapshot.model_validate(data)
        if (result.venue != venue or result.live.venue != venue or not result.paper_only or result.order_authority
                or not result.model_sha256 or result.live.model.sha256 != result.model_sha256):
            raise ValueError
        replay = validated_replay(data.get("replay"), venue, result.live.model.model_dump())
        return dict(result.model_dump(), replay=replay)
    except FileNotFoundError:
        return {"venue": venue, "status": "OFFLINE", "order_authority": False}
    except (ValueError, KeyError, TypeError, OSError, OverflowError):
        raise HTTPException(503, "Invalid India paper snapshot") from None
