"""Read-only paper validation and rollback audit."""
from typing import Literal

from fastapi import APIRouter, HTTPException

from .midnight_regime_api import Broker
from .midnight_routes import Pair

router = APIRouter(prefix="/api/midnight-monitor")


@router.get("/performance")
def performance(broker: Broker, symbol: Pair, scope: Literal["historical", "prospective"] = "prospective"):
    from scripts import midnight_monitor as study

    from scripts.midnight_paper import portfolio

    try:
        root, roots = study.study_root(), study.inputs()
        result = study.performance(root, roots, broker, symbol, scope)
        result["portfolio"] = portfolio(root, roots, broker, scope)
        return result
    except FileNotFoundError as exc:
        raise HTTPException(409, "Missing paper study or source files. Check the registered study folders.") from exc
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
        raise HTTPException(409, "Paper verification failed. Check source receipts and code before retrying.") from exc
