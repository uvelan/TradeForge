"""Read-only India paper dashboard. Only local simulation receipts are exposed."""
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict

from . import config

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
                and all(t.closed_ms is not None for t in record.trades)):
            return record.model_dump()
    except (ValueError, OverflowError):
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
    except (ValueError, KeyError, TypeError, OSError):
        raise HTTPException(503, "Invalid India paper snapshot") from None
