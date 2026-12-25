"""Market data, MT5 streaming, dataset coverage, and archive import routes."""
from __future__ import annotations

import asyncio
from datetime import timedelta, timezone
import errno
from hashlib import sha256
import json
from typing import Literal
import uuid

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
import httpx
from pydantic import BaseModel, Field

market_router = APIRouter()
datasets_router = APIRouter()


def _main():
    from .. import main
    return main


@market_router.get('/api/market/status')
def market_status():return {'mt5':_main().mt5_connection(),'dukascopy':{'available':'MANUAL_IMPORT','notice':'Official S3 data can incur requester-pays charges.'},'demo':True}


@market_router.get('/api/market/candles')
def market_candles(symbol:str='EURUSD',timeframe:str='M5',source:str='DEMO',limit:int=Query(180,ge=10,le=1000),
                   include_latest:bool=False,start:int|None=None,end:int|None=None,
                   range_domain:Literal["UTC"]|None=None):
    m = _main()
    if (start is None) != (end is None) or (start is not None and source not in ("MT5_SAVED", "DUKASCOPY_SAVED")):
        raise HTTPException(422, "Provide both start and end UTC epoch seconds for a saved source")
    if source == "BINANCE_SPOT":
        if symbol != "BTCUSDT" or timeframe not in m.binance.INTERVALS:
            raise HTTPException(422, "Binance Spot supports BTCUSDT and the standard chart timeframes")
        try:
            candles = m.binance.historical_candles(timeframe, limit)
        except (httpx.HTTPError, ValueError) as error:
            raise HTTPException(503, "Binance Spot candle history unavailable") from error
        return {"source": source, "synthetic": False, "price_basis": "SPOT_TRADE_OHLC", "candles": candles}
    broker_week = source == 'MT5' and timeframe == 'W1'
    if (timeframe not in m.FRAME_MIN and not broker_week) or (source != 'MT5' and symbol not in m.BASE):
        raise HTTPException(422,'Unsupported instrument or timeframe')
    if source=='DEMO': return {'source':'DEMO','synthetic':True,'price_basis':'SIMULATED','feed_id':'demo-v1','candles':m.demo_candles(symbol,timeframe,limit)}
    if source=='MT5':
        provenance = {}
        try: candles=m.mt5_rates(symbol,timeframe,limit,include_latest=include_latest,provenance=provenance)
        except (RuntimeError,ValueError) as ex:raise HTTPException(503,str(ex)) from ex
        return {'source':'MT5','synthetic':False,'price_basis':'BROKER_BARS_UNSPECIFIED',**m.live_session_candles(candles,timeframe,provenance),
                'latest_unconfirmed':include_latest and bool(candles), **provenance}
    if source in ('MT5_SAVED','DUKASCOPY_SAVED'):
        return m.saved_market_candles(symbol,timeframe,source,limit,start,end,range_domain)
    raise HTTPException(422,'Unsupported source')


@market_router.get('/api/market/quote')
def quote(symbol:str='EURUSD',source:str='DEMO'):
    m = _main()
    if source != 'MT5' and symbol not in m.BASE:raise HTTPException(422,'Unsupported symbol')
    if source=='DEMO':
        b=m.demo_candles(symbol,'M5',30)[-1]
        return {'source':'DEMO','synthetic':True,'symbol':symbol,'bid':b['close'],
          'ask':round(b['close']+(0.0001 if symbol in ('EURUSD','GBPUSD') else 0.01 if symbol=='USDJPY' else .2),5),
          'as_of':m.datetime.fromtimestamp(b['time'],timezone.utc).isoformat(), 'stale':True}
    if source!='MT5':raise HTTPException(422,'Unsupported source')
    try:return m.mt5_quote(symbol)
    except (RuntimeError,ValueError) as ex:raise HTTPException(503,str(ex)) from ex


@market_router.get('/api/market/mt5/depth')
def broker_depth(symbol: str = Query(min_length=1, max_length=64)):
    if not symbol.strip():
        raise HTTPException(422, "Provide a broker instrument")
    try:
        return _main().mt5_depth(symbol)
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error


@market_router.get('/api/market/mt5/symbols')
def broker_symbols():
    try:
        return _main().mt5_symbols()
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error


@market_router.get('/api/market/mt5/stream')
async def stream_mt5_market(
    request: Request,
    symbol: str = 'EURUSD',
    timeframe: str = 'M5',
    limit: int = Query(10, ge=2, le=1000),
    include_latest: bool = True,
    quote_symbols: str = '',
):
    symbols = tuple(dict.fromkeys(s.strip() for s in quote_symbols.split(',') if s.strip()))[:16]
    try:
        chunks = await _main().mt5_stream_hub.open_stream(
            symbol=symbol,
            timeframe=timeframe,
            limit=limit,
            include_latest=include_latest,
            quote_symbols=symbols,
            is_disconnected=request.is_disconnected,
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error
    return StreamingResponse(
        chunks,
        media_type='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no', 'Connection': 'keep-alive'},
    )


@datasets_router.get('/api/datasets')
def datasets():return _main().rows('SELECT * FROM datasets ORDER BY created_at DESC LIMIT 500')


@datasets_router.get('/api/datasets/{dataset_id}/coverage')
def dataset_coverage(dataset_id:str):
    m = _main()
    dataset = m.one("SELECT * FROM datasets WHERE id=? AND kind='candles'", (dataset_id,))
    if not dataset:
        raise HTTPException(404, "Candle partition unavailable")
    try:
        step = m.FRAME_MIN[dataset["timeframe"]] * 60
        values = m.read_partition(dataset)
        first = int(m.datetime.fromisoformat(dataset["first_time"]).timestamp())
        end = int(m.datetime.fromisoformat(dataset["last_time"]).timestamp()) + step
        if not values:
            raise ValueError("Candle partition is empty")
        gaps, duplicates = [], 0
        truncated = dataset["rows_count"] > len(values)
        cursor = values[0]["time"] if truncated else first
        previous = None
        for candle in values:
            timestamp = candle["time"]
            if timestamp % step or not first <= timestamp < end or timestamp < cursor - step:
                raise ValueError("Candle partition timestamps do not match its registered interval")
            if timestamp == cursor - step:
                if previous != candle:
                    raise ValueError("Conflicting duplicate candles")
                duplicates += 1
                continue
            if timestamp > cursor:
                gaps.append({"start": cursor, "end": timestamp})
            cursor = timestamp + step
            previous = candle
        if cursor < end:
            gaps.append({"start": cursor, "end": end})
        return {"source":dataset["provider"]+"_SAVED","synthetic":False,"symbol":dataset["symbol"],
                "timeframe":dataset["timeframe"],"feed_id":dataset["feed_id"],"price_basis":dataset["price_basis"],
                "candles":values[-1:], "origin":m.candle_origin(dataset, values, step), "partitions":[{"id":dataset["id"],"sha256":dataset["sha256"]}],
                "coverage":{"start":first,"end":end,"gaps":gaps,"duplicate_bars":duplicates,
                            "truncated":truncated}}
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        raise HTTPException(409, f"UNTRUSTED: {error}") from error


class MT5Import(BaseModel):
    symbol:str='EURUSD'
    timeframe:str='M5'
    limit:int=Field(300,ge=10,le=2000)


@datasets_router.post('/api/market/import/mt5')
def import_mt5(inp:MT5Import):
    m = _main()
    try:
        provenance = {}
        rates=m.mt5_rates(inp.symbol,inp.timeframe,inp.limit,provenance=provenance)
        if not rates: raise RuntimeError('No completed MT5 bars were returned')
        if not provenance.get("feed_id"): raise RuntimeError("MT5 feed and price basis are unavailable")
        feed='mt5-'+sha256(provenance["feed_id"].encode()).hexdigest()[:12]
        return m.write_partition('MT5',feed,inp.symbol,'candles',inp.timeframe,provenance["price_basis"],rates)
    except (RuntimeError,ValueError,ImportError) as ex:raise HTTPException(503,str(ex)) from ex


@datasets_router.post('/api/market/import/bi5')
async def import_dukascopy_bi5(symbol:str,day:str,hour:int|None=Query(None,ge=0,le=23),file:UploadFile=File(...)):
    m = _main()
    payload=await file.read(m.BI5_UPLOAD_MAX_BYTES + 1)
    if len(payload) > m.BI5_UPLOAD_MAX_BYTES:
        raise HTTPException(413, "BI5 files must fit within 40,000,000 bytes")
    try:
        if symbol not in m.BASE:raise ValueError('Unsupported symbol')
        date=m.datetime.strptime(day,'%Y-%m-%d').replace(tzinfo=timezone.utc)
        start = date + timedelta(hours=hour or 0)
        end = start + (timedelta(hours=1) if hour is not None else timedelta(days=1))
        if end > m.datetime.now(timezone.utc):
            raise ValueError("Select a completed UTC hour or day")
        return await asyncio.to_thread(m.import_bi5,payload,symbol,date,hour)
    except (RuntimeError,ValueError,ImportError) as ex:raise HTTPException(422,str(ex)) from ex


@datasets_router.post('/api/market/import/reviewed')
async def import_reviewed_archive(file: UploadFile = File(...)):
    m = _main()
    payload = await file.read(m.REVIEWED_ARCHIVE_MAX_BYTES + 1)
    if len(payload) > m.REVIEWED_ARCHIVE_MAX_BYTES:
        raise HTTPException(413, "Reviewed archive files must fit within 1 MiB")
    try:
        return await asyncio.to_thread(m.import_reviewed, payload)
    except OSError as error:
        if error.errno == errno.ENOSPC:
            raise HTTPException(507, "Insufficient storage to publish the archive") from error
        raise
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except RuntimeError as error:
        raise HTTPException(409, str(error)) from error


@datasets_router.post('/api/market/import/mt5-deals')
def import_deals(days:int=Query(30,ge=1,le=365)):
    m = _main()
    try:deals=m.mt5_recent_deals(days)
    except RuntimeError as ex:raise HTTPException(503,str(ex)) from ex
    imported=0
    with m.transaction() as db:
        for deal in deals:
            cur=db.execute('INSERT OR IGNORE INTO imported_fills(id,broker_key,deal_id,symbol,payload,imported_at) VALUES(?,?,?,?,?,?)',
              (str(uuid.uuid4()),deal['broker_key'],deal['deal_id'],deal['symbol'],json.dumps(deal['payload']),m.utc_now()))
            imported+=cur.rowcount
    return {'imported':imported,'seen':len(deals),'note':'Raw broker deals imported, not yet grouped or financially reconciled'}


@datasets_router.get('/api/market/imported-deals')
def imported_deals():return _main().rows('SELECT id,symbol,imported_at FROM imported_fills ORDER BY imported_at DESC LIMIT 200')
