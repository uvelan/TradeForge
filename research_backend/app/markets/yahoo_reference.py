"""Display-only Indian equity prices. No broker depth, captures or trading inputs."""
import asyncio
from collections import OrderedDict
from datetime import datetime
from math import isfinite
from threading import Lock
from time import monotonic

from fastapi import HTTPException

from . import calendar, daily_history, providers
from .contracts import IST, check, units

REFRESH_SECONDS = 20
RATE_LIMIT_SECONDS = 120
MAX_LISTINGS = 64


def epoch(value):
    # yfinance may format metadata timestamps as exchange-local pandas timestamps.
    if isinstance(value, datetime):
        check(value.utcoffset() is not None, "Missing exchange timezone", 502)
        value = value.timestamp()
    check(type(value) in (int, float) and 946684800 <= value < 4102444800, "Invalid price timestamp", 502)
    return int(value * 1000)


def paise(value):
    check(type(value) in (float, int) and isfinite(value) and 0 < value <= 1e10, "Invalid price", 502)
    # Chart data can have small float32 representation errors at the paise boundary.
    check(abs(value*100-round(value*100)) <= min(.1, max(.001, value*1e-5)), "Off-grid price", 502)
    return units(round(value,2),100)


def decode(req, frame, meta, received):
    exchange, suffix = {"NSE":("NSI",".NS"),"BSE":("BSE",".BO")}[req.venue]
    ticker = req.symbol+suffix
    check(meta.get("symbol")==ticker and meta.get("exchangeName")==exchange
          and meta.get("instrumentType")=="EQUITY" and meta.get("currency")=="INR"
          and meta.get("dataGranularity")=="1m", "Yahoo listing or interval mismatch", 502)
    observed = epoch(meta["regularMarketTime"])
    check(observed <= received+5000, "Future Yahoo price", 502)
    day = datetime.fromtimestamp(observed/1000,IST).date()
    last = paise(meta["regularMarketPrice"])
    previous = meta.get("chartPreviousClose")
    check(len(frame)<=1440, "Unexpected chart size", 502)
    points = []
    for stamp, value in frame["Close"].items():
        t = epoch(stamp)
        if datetime.fromtimestamp(t/1000,IST).date()!=day or t+60000>observed:
            continue
        check(t%60000==0 and (not points or points[-1][0]<t), "Invalid Yahoo minute order", 502)
        points.append([t,paise(float(value))])
    return dict(provider="Yahoo Finance", symbol=req.symbol, venue=req.venue, ticker=ticker,
                last=last, observed=observed, received=received, points=points,
                previous=paise(previous) if previous is not None else None)


def download(req):
    try:
        import yfinance as yf
        from yfinance.exceptions import YFRateLimitError
    except ImportError:
        raise HTTPException(503,"Yahoo unavailable") from None
    ticker = req.symbol + {"NSE":".NS","BSE":".BO"}[req.venue]
    if not daily_history._gate.acquire(blocking=False):
        raise HTTPException(409,"History download in progress")
    try:
        daily_history.yahoo_slot()
        asset = yf.Ticker(ticker)
        frame = asset.history(period="1d",interval="1m",auto_adjust=False,actions=False,
                              repair=False,timeout=5,raise_errors=True)
        return decode(req,frame,asset.history_metadata,providers.now())
    except YFRateLimitError:
        raise HTTPException(429,"Yahoo rate limited") from None
    finally:
        daily_history._gate.release()


def classify(req, data, now, error=None):
    if not data:
        return dict(provider="Yahoo Finance",status="UNAVAILABLE",error=error)
    observed = data["observed"]
    if observed > now+5000:
        return dict(provider="Yahoo Finance",status="UNAVAILABLE",error="Check system clock")
    today = datetime.fromtimestamp(now/1000,IST).date()
    schedule = calendar.schedule(req.venue,today)
    closed = schedule.closed if schedule else today.weekday()>=5
    segments = [] if closed else calendar.segments(req.venue,today)
    session = next(((a,b) for a,b in segments if a<=now<b),None)
    delay = 900000 if req.venue=="BSE" else 0
    stale_at = observed + delay + 90000
    live_until = observed + 30000
    if not session:
        status = "MARKET CLOSED"
    elif error or observed<session[0] or now>=stale_at:
        status = "STALE"
    elif delay or now>=live_until:
        status = "DELAYED"
    else:
        status = "LIVE"
    points = data["points"]
    gaps = sum((b[0]-a[0])//60000-1 for a,b in zip(points,points[1:]))
    return dict(data,status=status,delay_minutes=delay//60000,live_until=live_until,
                stale_at=stale_at,session_end=session[1] if session else None,
                gap_minutes=gaps,error=error,reference_only=True)


class Cache:
    """Bounded per-server cache shared by tabs. A failed refresh never advances price time."""
    def __init__(self):
        self.entries = OrderedDict()
        self.lock = Lock()
        self.queue = asyncio.Lock()
        self.blocked_until = 0

    def read(self, req):
        key = (req.venue,req.symbol)
        with self.lock:
            now = monotonic()
            due,data,error = self.entries.get(key,(0,None,None))
            if now < due:
                return data,error
            if now < self.blocked_until:
                return data,"Rate limited"
            try:
                fresh = download(req)
                check(not data or fresh["observed"]>=data["observed"], "Out-of-order price", 502)
                data,error = fresh,None
            except HTTPException as exc:
                error = {429:"Rate limited",409:"History busy"}.get(exc.status_code,"Unavailable")
                if exc.status_code==429:
                    self.blocked_until = monotonic()+RATE_LIMIT_SECONDS
            except Exception:
                # Never propagate provider responses, URLs or parser diagnostics to the client.
                error = "Unavailable"
            self.entries[key] = (monotonic()+REFRESH_SECONDS,data,error)
            self.entries.move_to_end(key)
            if len(self.entries)>MAX_LISTINGS:
                self.entries.popitem(last=False)
            return data,error

    async def reference(self, req):
        try:
            async with asyncio.timeout(8):
                # Queue tabs before allocating a worker. A timed-out waiter must
                # never start an additional upstream request after cancellation.
                async with self.queue:
                    data,error = await asyncio.to_thread(self.read,req)
                return await asyncio.to_thread(classify,req,data,providers.now(),error)
        except TimeoutError:
            return dict(provider="Yahoo Finance",status="UNAVAILABLE",error="Timed out")
