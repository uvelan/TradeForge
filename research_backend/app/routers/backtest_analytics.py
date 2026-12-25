"""Backtest execution, persistence, and quote-path inspection routes."""
from __future__ import annotations

from decimal import Decimal
from hashlib import sha256
import json

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field

router = APIRouter()


def _main():
    from .. import main
    return main


class BacktestRequest(BaseModel):
    symbol: str = Field(default="EURUSD", max_length=64)
    timeframe: str = Field(default="M5", max_length=4)
    source: str = Field(default="DEMO", max_length=30)
    target_r: float = Field(default=2, ge=1, le=5)
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)
    tick_dataset_id: str | None = Field(default=None,max_length=100)
    tick_archive_range: bool = False
    slippage_bps: Decimal = Field(default=Decimal(0),ge=0,le=100)
    commission_bps: Decimal = Field(default=Decimal(0),ge=0,le=100)
    max_quote_gap_seconds: int = Field(default=60,ge=1,le=60)


@router.get('/api/backtest')
def backtest(symbol:str='EURUSD',timeframe:str='M5',source:str='DEMO',target_r:float=Query(2.0,ge=1,le=5),
             start:int|None=None,end:int|None=None,tick_dataset_id:str|None=None, tick_archive_range:bool=False,
             slippage_bps:Decimal=Query(Decimal(0),ge=0,le=100),
             commission_bps:Decimal=Query(Decimal(0),ge=0,le=100),
             max_quote_gap_seconds:int=Query(60,ge=1,le=60)):
    return _main().calculate_backtest(BacktestRequest(
        symbol=symbol,timeframe=timeframe,source=source,target_r=target_r,start=start,end=end,
        tick_dataset_id=tick_dataset_id,tick_archive_range=tick_archive_range,slippage_bps=slippage_bps,commission_bps=commission_bps,
        max_quote_gap_seconds=max_quote_gap_seconds,
    ))["result"]


@router.post('/api/backtest/runs',status_code=201)
def save_backtest(request:BacktestRequest):
    m = _main()
    return m.persist_backtest(m.calculate_backtest(request))


@router.get('/api/backtest/runs')
def backtest_runs(limit:int=Query(40,ge=1,le=100)):
    m = _main()
    return [m.run_summary(row) for row in m.rows("SELECT id,summary,created_at FROM backtest_runs ORDER BY created_at DESC,id LIMIT ?",(limit,))]


@router.get('/api/backtest/runs/{run_id}')
def load_backtest(run_id:str):
    row = _main().one("SELECT * FROM backtest_runs WHERE id=?", (run_id,))
    if row is None:
        raise HTTPException(404,"Backtest run unavailable")
    if sha256(row["payload"].encode()).hexdigest() != run_id:
        raise HTTPException(409,"Saved run checksum mismatch")
    return {"id":run_id,"created_at":row["created_at"],**json.loads(row["payload"])}


@router.get('/api/backtest/runs/{run_id}/trades/{trade_index}/quotes')
def run_quotes(run_id:str,trade_index:int,response:Response,offset:int=Query(0,ge=0,le=500_000),limit:int=Query(250,ge=1,le=2000)):
    m = _main()
    snapshot = m.load_backtest(run_id)
    result = snapshot["result"]
    if not 0<=trade_index<len(result["trades"]):
        raise HTTPException(404,"Trade not found in run")
    if "execution_model" not in result:
        raise HTTPException(409,"This OHLC run has no recorded quote path")
    trade = result["trades"][trade_index]
    lineage = result["lineage"]
    partitions = lineage.get("tick_partitions") or [lineage["tick_partition"]]
    datasets = []
    for partition in partitions:
        row = m.one("SELECT * FROM datasets WHERE id=? AND kind='ticks'", (partition["id"],))
        if row is None or row["sha256"] != partition["sha256"]:
            raise HTTPException(409,"Original quote partition unavailable")
        datasets.append(row)
    try:
        if result["execution_model"].get("version") == 2:
            quotes = m.read_v2_quote_evidence(datasets)
            response.headers["X-TradeForge-Quote-Order"] = "historical-v2"
        else:
            period = result.get("replay_coverage", {}).get("required_period")
            quotes = m.read_tick_partitions(datasets, period=period)
    except (RuntimeError,OSError,ValueError,KeyError) as error:
        raise HTTPException(409,f"Original quote partitions failed verification: {error}") from error
    start = (trade["entry_time_ms"],trade["entry_source_order"])
    end = (trade["exit_time_ms"],trade["exit_source_order"])
    path = sorted((q for q in quotes if start <= (q["time_ms"],q["source_order"]) <= end),
                  key=lambda quote:(quote["time_ms"],quote["source_order"]))
    return {"items":path[offset:offset+limit],"total":len(path),
            "next_offset":offset+limit if offset+limit < len(path) else None}
