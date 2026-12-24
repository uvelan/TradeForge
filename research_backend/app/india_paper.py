"""Read-only India paper dashboard. Only local simulation receipts are exposed."""
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Response

from . import config

ROOT = config.MARKET_DIR / "india-paper"
router = APIRouter()


@router.get("/india-paper/{venue}")
def snapshot(venue: Literal["NSE", "BSE"], response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        data = json.loads((ROOT / (venue + ".json")).read_bytes())
        if (data["venue"] != venue or data["provider"] != "UPSTOX" or data["currency"] != "INR"
                or data["paper_only"] is not True or data["order_authority"] is not False
                or data["live"]["model"]["sha256"] != data["model_sha256"]
                or (data.get("replay") and data["replay"]["model"]["sha256"] != data["model_sha256"])):
            raise ValueError
        return data
    except FileNotFoundError:
        return {"venue": venue, "status": "OFFLINE", "order_authority": False}
    except (ValueError, KeyError, TypeError, OSError):
        raise HTTPException(503, "Invalid India paper snapshot") from None
