"""Read-only FX research from one provider. Never simulate across an intraday hole."""
import asyncio
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import Field

from ..backtest import breakout_backtest
from ..market import FRAME_MIN
from . import daily_adapters, daily_history, minute_routing
from .contracts import Instrument, check

router = APIRouter()


class Breakout(Instrument):
    timeframe: str
    priority: list[str] = Field(min_length=1,max_length=3)


def aggregate(rows, step, scale, minutes=1):
    groups = {}
    for t, o, h, l, c, _ in rows:
        block = t//(step*60000)*step*60
        groups.setdefault(block, []).append((o,h,l,c))
    return [dict(time=t, open=values[0][0]/scale, close=values[-1][3]/scale,
                 high=max(r[1] for r in values)/scale, low=min(r[2] for r in values)/scale)
            for t,values in groups.items() if len(values)*minutes==step]


def contiguous(bars, seconds):
    runs = [[]]
    for bar in bars:
        if runs[-1]:
            previous = runs[-1][-1]["time"]
            if bar["time"] != previous+seconds:
                runs.append([])
        runs[-1].append(bar)
    return max(runs, key=lambda part:(len(part),part[-1]["time"] if part else 0))[-700:]


def window_days(step, today):
    # A weekend splits a continuous run. Never count Monday and Friday as
    # adjacent days when the engine needs 25 consecutive H1 or H4 bars.
    count = 5 if step == 240 else 2 if step == 60 else 1
    last = today - timedelta(days=1)
    while last.weekday() >= 5 or last.weekday()+1 < count:
        last -= timedelta(days=1)
    return [last-timedelta(days=i) for i in reversed(range(count))]


async def intraday(req, step, today):
    days = window_days(step,today)
    best = None
    attempts = []
    for name in req.priority:
        bars = []
        origin = None
        minutes = 60 if step >= 60 and name in ("MT5", "Yahoo") else 1
        try:
            for day in days:
                spec = minute_routing.MinuteRequest(venue="FX",symbol=req.symbol,day=str(day),priority=[name])
                end = int(spec.bounds[1].timestamp())*1000
                rows, identity = await minute_routing.candidate(spec,name,end,minutes)
                check(origin is None or identity == origin, "Provider changed within the range", 502)
                origin = identity
                bars.extend(aggregate(rows,step,req.scale,minutes))
        except daily_adapters.ADAPTER_ERRORS:
            attempts.append(name+" unavailable")
            continue
        series = contiguous(bars,step*60)
        absent = len(days)*1440//step-len(bars)
        if len(series)>=25 and (best is None or
                (len(series),-absent) > (len(best["candles"]),-best["omitted_intervals"])):
            best = dict(source=name, candles=series, synthetic=False, price_basis="CLOSE" if name=="Yahoo" else "BID",
                        timezone="UTC", feed=origin, input_minutes=minutes, omitted_intervals=absent)
        if not absent and best:
            break
        attempts.append(f"{name} · {absent} absent or incomplete intervals")
    check(best, "No continuous 25-bar window. " + " · ".join(attempts), 502)
    best.update(attempts=attempts)
    return best


@router.post("/breakout",status_code=201)
async def run(req: Breakout):
    from ..main import persist_backtest
    check(req.venue=="FX" and req.timeframe in FRAME_MIN, "Select a supported Forex interval")
    minute_routing.validate("FX",req.priority)
    today = datetime.now(UTC).date()
    if req.timeframe=="D1":
        spec = daily_history.History(venue="FX",symbol=req.symbol,start=str(today-timedelta(days=731)),
                                     end=str(today-timedelta(days=1)),priority=req.priority)
        record = await asyncio.to_thread(daily_history.download,spec)
        data = record["data"]
        series = [dict(time=int(datetime.fromisoformat(b["date"]).replace(tzinfo=UTC).timestamp()),
                       **{k:b[k] for k in ("open","high","low","close")}) for b in data["bars"]]
        market = dict(source=record["routing"]["selected"], candles=series, synthetic=False,
                      price_basis=data.get("price_type","Close"), timezone=data.get("timezone"),
                      history=record["id"], omitted_intervals=len(data["missing"]), attempts=record["routing"]["failures"])
    else:
        market = await intraday(req,FRAME_MIN[req.timeframe],today)
    candles = market["candles"]
    try:
        result = breakout_backtest(candles)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    result.update(source=market["source"],synthetic=False,symbol=req.symbol,timeframe=req.timeframe,
                  warnings=market["attempts"],omitted_intervals=market["omitted_intervals"],
                  first_bar=candles[0]["time"],last_bar=candles[-1]["time"],bars=len(candles))
    return await asyncio.to_thread(persist_backtest,dict(schema_version=1,engine_version=2,
        parameters=dict(req.model_dump(),source="AUTO",target_r=2),market=market,result=result))
