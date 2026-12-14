"""Explicit one-hour historical downloads, isolated from broker and recording APIs."""

from datetime import UTC, datetime, timedelta
from threading import BoundedSemaphore
from time import monotonic
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .historical_import import import_bi5

router = APIRouter(prefix="/api/market/import")
_slot = BoundedSemaphore(1)
MAX_BYTES = 8 * 1024 * 1024


class Hour(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    symbol: Literal["EURUSD", "GBPUSD", "USDJPY", "XAUUSD"]
    day: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    hour: int = Field(ge=0, le=23)


def download(url):
    deadline = monotonic() + 30
    with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
        with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
            if response.status_code in (204, 404):
                raise HTTPException(404, "No published ticks for this hour")
            response.raise_for_status()
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise HTTPException(502, "Unexpected archive transport encoding")
            payload = bytearray()
            for chunk in response.iter_raw():
                if monotonic() > deadline:
                    raise HTTPException(504, "Archive download exceeded time budget")
                if len(payload) + len(chunk) > MAX_BYTES:
                    raise HTTPException(502, "Archive exceeds hourly download limit")
                payload.extend(chunk)
            if not payload:
                raise HTTPException(404, "Empty archive hour")
            return bytes(payload)


@router.post("/dukascopy-hour")
def fetch_hour(request: Hour):
    try:
        day = datetime.strptime(request.day, "%Y-%m-%d").replace(tzinfo=UTC)
        end = day + timedelta(hours=request.hour + 1)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(422, "Invalid UTC date") from exc
    if day.year < 2000 or end > datetime.now(UTC):
        raise HTTPException(422, "Choose a completed UTC hour from 2000 onward")
    # Dukascopy month directories are zero-based. No user-provided URLs or headers.
    url = (
        f"https://datafeed.dukascopy.com/datafeed/{request.symbol}/{day.year:04}/"
        f"{day.month - 1:02}/{day.day:02}/{request.hour:02}h_ticks.bi5"
    )
    if not _slot.acquire(blocking=False):
        raise HTTPException(409, "An archive download is already running")
    try:
        try:
            payload = download(url)
        except httpx.HTTPError as exc:
            raise HTTPException(502, "Dukascopy archive unavailable") from exc
        try:
            receipt = import_bi5(payload, request.symbol, day, request.hour)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {**receipt, "source_url": url, "live": False}
    finally:
        _slot.release()
