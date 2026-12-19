"""Display-only Indian equity prices. No broker depth, captures or trading inputs."""
import asyncio
from collections import OrderedDict
from datetime import datetime
from math import isfinite, isnan
from struct import Struct
from threading import Lock
from time import monotonic

from fastapi import HTTPException

from . import calendar, daily_history, providers
from .contracts import IST, check, units

REFRESH_SECONDS = 20
RATE_LIMIT_SECONDS = 120
MAX_LISTINGS = 64
REQUEST_TIMEOUT = 8
_FLOAT32 = Struct("!f")


def epoch(value):
    # yfinance may format metadata timestamps as exchange-local pandas timestamps.
    if isinstance(value, datetime):
        check(value.utcoffset() is not None, "Missing exchange timezone", 502)
        value = value.timestamp()
    check(type(value) in (int, float) and 946684800 <= value < 4102444800, "Invalid price timestamp", 502)
    return int(value * 1000)


def paise(value):
    check(type(value) in (float, int) and isfinite(value) and 0 < value <= 1e10, "Invalid price", 502)
    # Accept a rounded value only if encoding it as Yahoo's float32 produces
    # the exact reported number. A fixed tolerance rejects high-priced listings.
    rounded = round(value, 2)
    check(value == rounded or _FLOAT32.unpack(_FLOAT32.pack(rounded))[0] == value,
          "Off-grid price", 502)
    return units(rounded,100)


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
    candles = []
    ohlc = all(field in frame for field in ("Open","High","Low"))
    for stamp, value in frame["Close"].items():
        t = epoch(stamp)
        if datetime.fromtimestamp(t/1000,IST).date()!=day or t+60000>observed:
            continue
        check(t%60000==0 and (not points or points[-1][0]<t), "Invalid Yahoo minute order", 502)
        if not isnan(float(value)):
            close = paise(float(value))
            points.append([t,close])
            if ohlc:
                try:
                    o,h,l = (paise(float(frame.at[stamp,k])) for k in ("Open","High","Low"))
                except (HTTPException,ValueError,TypeError):
                    continue
                if l<=min(o,close) and h>=max(o,close):
                    candles.append([t,o,h,l,close])
    return dict(provider="Yahoo Finance", symbol=req.symbol, venue=req.venue, ticker=ticker,
                last=last, observed=observed, received=received, points=points, candles=candles,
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
        try:
            daily_history.yahoo_slot()
        except HTTPException as exc:
            # Local pacing is separate from a rate limit returned by Yahoo.
            if exc.status_code == 429:
                raise HTTPException(409,"History download in progress") from None
            raise
        asset = yf.Ticker(ticker)
        frame = asset.history(period="1d",interval="1m",auto_adjust=False,actions=False,
                              repair=False,timeout=5)
        check(not frame.empty,"No Yahoo data",502)
        return decode(req,frame,asset.history_metadata,providers.now())
    except YFRateLimitError:
        raise HTTPException(429,"Yahoo rate limited") from None
    finally:
        daily_history._gate.release()


def trading_segments(venue, day):
    schedule = calendar.schedule(venue,day)
    closed = schedule.closed if schedule else day.weekday()>=5
    return [] if closed else calendar.segments(venue,day)


def classify(req, data, now, error=None):
    if not data:
        return dict(provider="Yahoo Finance",status="UNAVAILABLE",error=error)
    observed = data["observed"]
    if observed > now+5000:
        return dict(provider="Yahoo Finance",status="UNAVAILABLE",error="Check system clock")
    today = datetime.fromtimestamp(now/1000,IST).date()
    segments = trading_segments(req.venue,today)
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
    # Count only elapsed trading minutes between bars. A scheduled break is
    # a discontinuity on the plot, but never a missing market observation.
    day = datetime.fromtimestamp(observed/1000,IST).date()
    trading = segments if day==today else trading_segments(req.venue,day)
    points = [p for p in data["points"] if any(a<=p[0] and p[0]+60000<=b for a,b in trading)]
    gaps = 0
    if points:
        start, end = points[0][0], points[-1][0]+60000
        expected = sum(max(0,min(b,end)-max(a,start))//60000 for a,b in trading)
        gaps = expected-len(points)
    times={p[0] for p in points}
    candles=[b for b in data.get("candles",[]) if b[0] in times]
    return dict(data,points=points,candles=candles if len(candles)==len(points) else [],
                status=status,delay_minutes=delay//60000,live_until=live_until,
                stale_at=stale_at,session_end=session[1] if session else None,
                gap_minutes=gaps,error=error,reference_only=True)


class Cache:
    """Bounded per-server cache shared by tabs. A failed refresh never advances price time."""
    def __init__(self):
        self.entries = OrderedDict()
        self.lock = Lock()
        self.queue = asyncio.Lock()
        self.blocked_until = 0
        self.downloading = False

    def cached(self, req):
        with self.lock:
            due,data,error = self.entries.get((req.venue,req.symbol),(0,None,None))
            now = monotonic()
            if now < due:
                return data,error
            if now < self.blocked_until:
                return data,"Rate limited"
            return None

    def read(self, req):
        cached = self.cached(req)
        if cached is not None:
            return cached
        key = (req.venue,req.symbol)
        with self.lock:
            data = self.entries.get(key,(0,None,None))[1]
            # Cancelling to_thread does not stop its underlying network call.
            # Never queue more downloads behind an abandoned worker.
            if self.downloading:
                return data,"History busy"
            self.downloading = True
        try:
            try:
                fresh = download(req)
                check(not data or fresh["observed"]>=data["observed"], "Out-of-order price", 502)
                data,error = fresh,None
            except HTTPException as exc:
                error = {429:"Rate limited",409:"History busy"}.get(exc.status_code,"Unavailable")
            except Exception:
                # Keep raw provider responses and diagnostics on the server.
                error = "Unavailable"
            with self.lock:
                now = monotonic()
                if error=="Rate limited":
                    self.blocked_until = now+RATE_LIMIT_SECONDS
                self.entries[key] = (now+REFRESH_SECONDS,data,error)
                self.entries.move_to_end(key)
                if len(self.entries)>MAX_LISTINGS:
                    self.entries.popitem(last=False)
            return data,error
        finally:
            with self.lock:
                self.downloading = False

    async def reference(self, req):
        cached = self.cached(req)
        if cached is not None:
            data,error = cached
        else:
            try:
                async with asyncio.timeout(REQUEST_TIMEOUT):
                    async with self.queue:
                        data,error = await asyncio.to_thread(self.read,req)
            except TimeoutError:
                with self.lock:
                    data = self.entries.get((req.venue,req.symbol),(0,None,None))[1]
                error = "Timed out"
        return await asyncio.to_thread(classify,req,data,providers.now(),error)
