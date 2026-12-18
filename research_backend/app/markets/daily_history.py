"""One verified Yahoo listing per request. Dates are inclusive provider session labels."""
from datetime import date, datetime, timedelta
from threading import Lock
from time import sleep
from typing import Literal

from fastapi import HTTPException

from .. import db
from . import calendar, daily_adapters, daily_store, providers
from .contracts import Instrument, check, digest

_gate = Lock()


def civil(text):
    try:
        day = date.fromisoformat(text)
        check(day.isoformat() == text, "Expected YYYY-MM-DD")
        return day
    except ValueError:
        raise HTTPException(422, "Expected a valid date in YYYY-MM-DD") from None


class History(Instrument):
    start: str
    end: str
    basis: Literal["CLOSE", "ADJUSTED"] = "CLOSE"
    refresh: bool = False
    # Omitted for the original Yahoo-only API and explicitly pinned Yahoo charts.
    priority: list[str] | None = None

    @property
    def ticker(self):
        return self.symbol + {"FX": "=X", "NSE": ".NS", "BSE": ".BO"}[self.venue]

    @property
    def name(self):
        return f"{self.ticker} · {self.start} – {self.end} · {self.basis}"


def yahoo_slot():
    # Serialize adjacent history requests without disguising a provider HTTP 429.
    try:
        providers.throttle("daily.yahoo", 1000)
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        sleep(1.05)
        providers.throttle("daily.yahoo", 1000)


def fetch(req, start, end):
    try:
        import yfinance as yf
        from yfinance.exceptions import YFRateLimitError
    except ImportError:
        raise HTTPException(503, "Install TradeForge's locked yfinance dependencies or import CSV.") from None
    if not _gate.acquire(blocking=False):
        raise HTTPException(429, "Another Yahoo download is active. Retry when it finishes.")
    try:
        yahoo_slot()
        asset = yf.Ticker(req.ticker)
        frame = asset.history(start=start.isoformat(), end=(end+timedelta(days=1)).isoformat(),
                              interval="1d", auto_adjust=False, actions=True, timeout=12, repair=False)
        check(not frame.empty, "Yahoo returned no daily bars for this ticker and period. Try a different range or CSV.", 502)
        return frame, asset.history_metadata, yf.__version__
    except HTTPException:
        raise
    except YFRateLimitError:
        raise HTTPException(429, "Yahoo limited this request. Wait before retrying or open saved data.") from None
    except Exception:
        raise HTTPException(502, "Yahoo history unavailable. Check access and ticker coverage or use CSV.") from None
    finally:
        _gate.release()


def checked_bars(req, frame, meta, start, end):
    venue = {"NSE": "NSI", "BSE": "BSE", "FX": "CCY"}[req.venue]
    category = "CURRENCY" if req.venue == "FX" else "EQUITY"
    check(meta.get("symbol") == req.ticker and meta.get("currency") == req.currency
          and meta.get("exchangeName") == venue and meta.get("instrumentType") == category,
          "Yahoo listing, exchange or currency did not match. No history saved.", 502)
    check(len(frame) <= (end-start).days+1, "Unexpected number of daily prices", 502)
    bars = []
    for stamp, values in frame.sort_index().iterrows():
        day = stamp.date()
        check(start <= day <= end and (not bars or day.isoformat() > bars[-1]["date"]),
              "Duplicate or out-of-range Yahoo session", 502)
        o, h, low, c = (float(values[k]) for k in ("Open", "High", "Low", "Close"))
        div, split = (float(values.get(k, 0)) for k in ("Dividends", "Stock Splits"))
        adj = float(values["Adj Close"]) if req.basis == "ADJUSTED" else c
        check(all(0 < x < 1e12 for x in (o, h, low, c, adj)) and 0 <= div < 1e12 and 0 <= split < 1e8,
              "Incomplete or invalid daily prices from Yahoo. Try a shorter range or use CSV.", 502)
        # FX closes can fall just outside the provider range. Preserve originals
        # and flag bounded corrections instead of shifting any open or close.
        tolerance = c * .001 if req.venue == "FX" else 0
        check(low <= min(o, c)+tolerance and h >= max(o, c)-tolerance and h >= low,
              "Inconsistent high or low in Yahoo history", 502)
        ratio = adj / c
        volume = float(values.get("Volume", 0))
        check(0 <= volume < 1e18 and 1e-8 <= ratio <= 1e8, "Invalid volume or adjustment factor", 502)
        raw_range = [low, h] if low > min(o,c) or h < max(o,c) else None
        bars.append(dict(date=day.isoformat(), reported_range=raw_range, open=o*ratio, high=max(h,o,c)*ratio, low=min(low,o,c)*ratio,
                         close=adj, volume=int(volume), dividend=div, split=split, factor=ratio))
    return bars


def gaps(req, start, end, bars):
    overrides = {}
    if req.venue != "FX":
        for item in db.rows("""SELECT json_extract(payload,'$.day') AS day,
                            json_extract(payload,'$.closed') AS closed FROM desk_policy
                            WHERE key LIKE ? OR key LIKE ? ORDER BY key""",
                            (f"day/{req.venue}/%", f"auto-day/{req.venue}/%")):
            overrides[item["day"]] = item["closed"]
    present = {b["date"] for b in bars}
    missing = []
    day = start
    while day <= end:
        closed = day.weekday() >= 5
        if req.venue == "NSE" and day.year in calendar.ANNUAL:
            schedule = calendar.resolve_schedule(req.venue, day, None)
            # An announced session can lack verified hours. A daily bar may
            # still be missing, while an intraday request must wait.
            closed = schedule.closed if schedule else day.isoformat() not in calendar.NSE_NOTICES
        if not overrides.get(day.isoformat(), closed) and day.isoformat() not in present:
            missing.append(day.isoformat())
        day += timedelta(days=1)
    return missing


def download(req: History):
    start, end = civil(req.start), civil(req.end)
    check(date(1970,1,1) <= start < end < datetime.now(req.zone).date() and (end-start).days <= 36525,
          "Choose completed days from 1970 through yesterday, up to 100 years.")
    if req.priority is None:
        return one(req, start, end, "Yahoo")
    allowed = {"MT5", "Dukascopy", "Yahoo"} if req.venue == "FX" else {"Kite", "Yahoo"}
    check(req.priority and set(req.priority) <= allowed and len(set(req.priority)) == len(req.priority),
          "Choose distinct history providers for this market")
    order = req.priority
    if req.basis == "ADJUSTED":
        check("Yahoo" in order, "Adjusted history requires Yahoo Finance")
        order = ["Yahoo"]
    failures = []
    for name in order:
        try:
            result = one(req, start, end, name)
        except HTTPException as exc:
            if exc.status_code not in (429, 502, 503, 504):
                raise
            reason = {429:"rate limited", 503:"unavailable", 504:"timed out"}.get(exc.status_code,
                       "incomplete or invalid data")
            failures.append(f"{name} {reason}")
            continue
        return dict(result, routing=dict(selected=name, failures=failures))
    raise HTTPException(502, "No usable history. " + " · ".join(failures) + ". Saved revisions are unchanged.")


def one(req, start, end, name):
    yahoo = name == "Yahoo"
    key = req.name if yahoo else f"{name} · {req.symbol} · {req.start} – {req.end} · CLOSE"
    current = daily_store.latest(req, "HISTORY", key)
    if current and not req.refresh:
        return current
    if yahoo:
        frame, meta, version = fetch(req, start, end)
        try:
            bars = checked_bars(req, frame, meta or {}, start, end)
            fields = dict(version=version, exchange=meta["exchangeName"], timezone=meta.get("exchangeTimezoneName"))
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            raise HTTPException(502, "Yahoo returned an unreadable price or session. No history saved.") from None
    else:
        try:
            bars, fields = daily_adapters.read(name, req, start, end)
        except daily_adapters.ADAPTER_ERRORS as exc:
            code = exc.status_code if isinstance(exc, HTTPException) and exc.status_code in (429,503,504) else 502
            raise HTTPException(code, f"{name} daily history unavailable") from None
    dates = [b["date"] for b in bars]
    check(dates and dates == sorted(set(dates)) and req.start <= dates[0] <= dates[-1] <= req.end,
          "Missing, repeated or unordered daily prices", 502)
    missing = gaps(req, start, end, bars)
    check(len(bars) >= 2 and len(missing) <= max(3, len(bars)//5) and
          (civil(bars[0]["date"])-start).days <= 7 and (end-civil(bars[-1]["date"])).days <= 7,
          f"{name} returned only partial coverage. Adjust the range or use a complete CSV.", 502)
    if current:
        check({b["date"] for b in current["data"]["bars"]} <= set(dates),
              "Refresh omitted saved dates. Existing revision retained.", 409)
    data = dict(provider="yfinance" if yahoo else name, ticker=req.ticker if yahoo else req.symbol,
                **fields, currency=req.currency, interval="1d",
                start=req.start, end=req.end, basis=req.basis, bars=bars, source_hash=digest(bars),
                missing=missing, range_flags=sum(b["reported_range"] is not None for b in bars),
                summary=f"{len(bars)} daily bars · {len(missing)} potential gaps")
    return daily_store.save(req, "HISTORY", key, data, expected=current["revision"] if current else 0)


def quality(req, data):
    bars = data["bars"]
    names = sorted({b.get("provider", data["provider"]) for b in bars})
    # Replaying a frozen revision must also replay its calendar assessment.
    missing = data["missing"]
    warnings = []
    if len(names) > 1:
        warnings.append("Multiple price sources in this backtest. Check differences in session boundaries and prices.")
    if missing:
        warnings.append(f"{len(missing)} potential missing sessions including unverified holidays. No prices were filled.")
    if data["range_flags"]:
        warnings.append(f'{data["range_flags"]} reported ranges were expanded to include the open and close.')
    if "Kite" in names:
        warnings.append("Kite candles do not include a separate corporate action ledger. Check splits and dividends.")
    return dict(providers=names, missing=missing, warnings=warnings)
