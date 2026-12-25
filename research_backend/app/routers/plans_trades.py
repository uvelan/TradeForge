"""Trade planning, lifecycle, risk evaluation, and analytics routes."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ..schemas import Outcome, RiskInput, TradePlan

router = APIRouter()


def _main():
    from .. import main
    return main


@router.get('/api/trades')
def trades(pre_trade_eligible: bool = False):return _main().list_trades(pre_trade_eligible)


@router.get('/api/midnight-strategy-plan/draft')
def midnight_plan_draft(run_id: str = Query(min_length=1, max_length=150),
                        case_id: str = Query(pattern=r'^[0-9a-f]{20}$'), at: int = Query(ge=0)):
    from ..strategy_plan import draft
    from ..schemas import StrategyPlanReference
    return draft(StrategyPlanReference(run_id=run_id, case_id=case_id, at=at))


@router.post('/api/trades',status_code=201)
def create(plan:TradePlan):return _main().create_trade(plan)


@router.get('/api/trades/{uid}')
def detail(uid:str):return _main().get_trade(uid)


@router.post('/api/trades/{uid}/revisions')
def update_plan(uid:str,plan:TradePlan,expected_version:int|None=Query(None,ge=1)):
    return _main().revise(uid,plan,expected_version)


class NoTrade(BaseModel):
    reason:str = Field(min_length=5,max_length=5000)


@router.post('/api/trades/{uid}/decline')
def no_trade(uid:str,decision:NoTrade):
    if len(decision.reason.strip())<5:
        raise HTTPException(422,"Provide the reason for passing on this trade")
    return _main().decline_trade(uid,decision.reason.strip())


@router.post('/api/trades/{uid}/close')
def record_outcome(uid:str,outcome:Outcome):return _main().close_trade(uid,outcome)


@router.post('/api/risk/evaluate')
def risk(inp:RiskInput):return _main().evaluate(inp.plan)


@router.get('/api/analytics')
def stats():return _main().analytics()
