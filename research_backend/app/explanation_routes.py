"""Serve only locally rebuilt explanations. Never accept model or client-supplied facts."""
from fastapi import APIRouter

from . import agent_explain, agent_rank, holdings
from .markets.contracts import check
from .markets.instrument_registry import Key

router = APIRouter(prefix="/explanations",route_class=holdings._PrivateRoute)


@router.get("")
def explain(case: str | None=None, key: Key | None=None):
    check((case is None)!=(key is None),"Select one ranking or example")
    report = agent_rank.example(case) if case is not None else agent_rank.detail(key)
    check(report["matched"] is True,"Original rules required to explain this selection",409)
    try:
        return agent_explain.build(report)
    except ValueError:
        check(False,"Explanation evidence unavailable",409)
