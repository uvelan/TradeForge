"""Automatic minute history for research. Preserve a single source for each session."""
import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import Field

from .. import db, market
from ..mt5_session_clock import SESSION_ZONES, broker_wall_label, session_utc_open
from . import daily_adapters, daily_history, history, providers, tape
from .contracts import Session, check

router = APIRouter()


class MinuteRequest(Session):
    priority: list[str] = Field(min_length=1, max_length=3)


class Fill(tape.Range):
    priority: list[str] = Field(min_length=1, max_length=2)


def validate(venue, order):
    allowed = {"MT5","Dukascopy","Yahoo"} if venue == "FX" else {"Kite","Yahoo"}
    check(set(order) <= allowed and len(order) == len(set(order)), "Invalid provider order")


def grid(value, req, *, yahoo=False):
    # MT5 doubles can carry binary noise. Yahoo FX often has finer precision
    # than the fixed-point replay format, so explicitly round to the nearest point.
    scaled = float(value)*req.scale
    tolerance = .5 if yahoo and req.venue == "FX" else max(.001, abs(scaled)*1e-7) if yahoo else 1e-6
    check(abs(scaled-round(scaled)) <= tolerance, "Off-grid price", 502)
    return Decimal(round(scaled))/req.scale


def mt5_rows(req, minutes=1):
    start, end = req.bounds
    feed = market.mt5_live_feed_id()
    zone = SESSION_ZONES.get(feed)
    check(zone, "Broker clock unavailable", 502)
    window = tuple(broker_wall_label(int(t.timestamp()), feed) for t in (start,end))
    meta = {}
    data = market.mt5_rates(req.symbol, "H1" if minutes == 60 else "M1", provenance=meta, window=window)
    check(meta.get("forex_currencies") == (req.symbol[:3], req.symbol[3:])
          and meta.get("feed_id") == feed and meta.get("price_basis") == "BID",
          "Unexpected MT5 contract", 502)
    rows = []
    for b in data:
        t = session_utc_open(b["time"], 60*minutes, zone)
        if t is not None:
            rows.append([datetime.fromtimestamp(t, UTC).isoformat(),
                         *(grid(b[k],req) for k in ("open","high","low","close")), b["volume"]])
    return rows, feed


def archive_rows(req):
    start, _ = req.bounds
    path = f"https://datafeed.dukascopy.com/datafeed/{req.symbol}/{start.year}/{start.month-1:02}/{start.day:02}/BID_candles_min_1.bi5"
    from ..dukascopy_source import download
    raw = download(path)
    return [[(start+timedelta(seconds=t)).isoformat(), *(Decimal(x)/req.scale for x in (o,h,l,c)), int(v)]
            for t,o,h,l,c,v in daily_adapters.decode_candles(raw,1440,60)], "BID_candles_min_1"


def yahoo_rows(req, minutes=1):
    interval = "1h" if minutes == 60 else "1m"
    start, end = req.bounds
    ticker = req.symbol + {"FX":"=X","NSE":".NS","BSE":".BO"}[req.venue]
    check(start >= datetime.now(UTC)-timedelta(days=31), "Outside Yahoo minute coverage", 502)
    with daily_history._gate:
        daily_history.yahoo_slot()
        try:
            import yfinance as yf
            asset = yf.Ticker(ticker)
            frame = asset.history(start=start, end=end, interval=interval, auto_adjust=False,
                                  actions=False, repair=False, timeout=10)
            meta = asset.history_metadata
        except Exception:
            raise HTTPException(502, "Yahoo minutes unavailable") from None
    check(meta.get("symbol") == ticker and meta.get("currency") == req.currency
          and meta.get("instrumentType") == ("CURRENCY" if req.venue=="FX" else "EQUITY")
          and meta.get("exchangeName") == {"FX":"CCY","NSE":"NSI","BSE":"BSE"}[req.venue]
          and meta.get("dataGranularity") in (("60m","1h") if minutes==60 else ("1m",)), "Unexpected Yahoo listing or interval", 502)
    rows = []
    for ts, row in frame.iterrows():
        check(ts.tzinfo and ts.second == ts.microsecond == 0, "Unexpected Yahoo clock", 502)
        prices = [grid(row[key],req,yahoo=True) for key in ("Open","High","Low","Close")]
        rows.append([ts.isoformat(), *prices, float(row["Volume"])])
    return rows, dict(ticker=ticker, rounded_to_scale=req.scale)


async def candidate(req, name, cutoff, minutes=1):
    if minutes == 60:
        check(req.venue == "FX" and name in ("MT5","Yahoo"), "Invalid hourly provider")
        fn = mt5_rows if name == "MT5" else yahoo_rows
        rows, source = await asyncio.to_thread(fn, req, minutes)
    elif name == "Kite":
        rows, source = await providers.history(req), "M1"
    else:
        fn = {"MT5":mt5_rows, "Yahoo":yahoo_rows, "Dukascopy":archive_rows}[name]
        rows, source = await asyncio.to_thread(fn, req)
    bars = await asyncio.to_thread(history.normalize, req, rows, cutoff, minutes=minutes)
    return bars, source


@router.post("/history/automatic")
async def automatic(req: MinuteRequest):
    validate(req.venue, req.priority)
    bounds = await asyncio.to_thread(lambda: req.bounds)
    start, end = [int(t.timestamp()*1000) for t in bounds]
    cutoff = min(end, providers.now()//60000*60000)
    check(cutoff > start, "No completed minutes yet")
    segments = await asyncio.to_thread(history.intervals, req, start, end)
    expected = sum(max(0,min(cutoff,b)-a)//60000 for a,b in segments)
    attempts = []
    best = None
    for name in req.priority:
        try:
            bars, source = await candidate(req, name, cutoff)
        except daily_adapters.ADAPTER_ERRORS:
            attempts.append(name+" unavailable")
            continue
        if best is None or len(bars) > len(best[1]):
            best = (name,bars,source)
        if len(bars) == expected:
            break
        attempts.append(f"{name} missing {expected-len(bars)} minutes")
    check(best, "No usable minutes. " + " · ".join(attempts), 502)
    name, bars, source = best
    provider = providers.lane(req.venue) if name == "Kite" else name.upper()
    basis = "TRADE" if req.venue != "FX" else "CLOSE" if name == "Yahoo" else "BID"
    saved = await asyncio.to_thread(history.publish, req, provider, basis, source, bars, cutoff)
    return dict(saved, attempts=attempts)


@router.post("/fill/automatic")
async def fill(req: Fill):
    check(req.venue != "FX", "Choose a cash exchange")
    validate(req.venue, req.priority)
    days = tape.period(req)
    check(len(days)*len(req.symbols) <= 90, "At most 90 instrument-days per request")
    results = []
    for d in days:
        for symbol in req.symbols:
            spec = MinuteRequest(venue=req.venue,symbol=symbol,day=d.isoformat(),priority=req.priority)
            row = dict(symbol=symbol, day=spec.day)
            results.append(row)
            old = await asyncio.to_thread(db.one, """SELECT id FROM market_hours WHERE venue=? AND symbol=?
                AND day=? AND missing=0 AND basis='TRADE' AND json_extract(payload,'$.through')=
                json_extract(payload,'$.end') ORDER BY rowid DESC LIMIT 1""", (req.venue,symbol,spec.day))
            if old:
                saved = await asyncio.to_thread(history.read, old["id"], inspection=True)
                row.update(id=old["id"], status="CONFLICT" if saved.get("quarantined") else "CACHED",
                           reason=saved["provider"])
                continue
            try:
                if len(results)>1:
                    await asyncio.sleep(1.05)
                result = await automatic(spec)
                status = "CONFLICT" if result.get("quarantined") else "PARTIAL" if (
                    result["missing"] or result["through"] != result["end"]) else "READY"
                row.update(status=status,id=result["id"],reason=" · ".join([result["provider"],*result["attempts"]]))
            except HTTPException as exc:
                row.update(status="UNAVAILABLE",reason=str(exc.detail))
    return results
