"""Capture Yahoo sector closes and same-listing volumes for offline replay.

Example: python -m scripts.replay_participation 2026-12-07 2026-12-11 INFY.NS RELIANCE.NS RELIANCE.BO
Dates are inclusive. Existing verified daily files are reused without overwriting.
"""
from datetime import date, timedelta
import argparse
import json

from research_backend.app import config
from research_backend.app.markets import daily_history
from research_backend.app.markets.contracts import canonical, check, digest
from research_backend.app.agent_participation import SECTORS


def download(ticker, start, end):
    import yfinance as yf
    daily_history.yahoo_slot()
    asset = yf.Ticker(ticker)
    frame = asset.history(start=start.isoformat(), end=(end+timedelta(days=1)).isoformat(),
                          interval="1m", auto_adjust=False, actions=False, repair=False, timeout=15)
    meta = asset.history_metadata
    index = ticker.startswith("^")
    check(not frame.empty and meta.get("symbol") == ticker and meta.get("currency") == "INR"
          and meta.get("exchangeTimezoneName") == "Asia/Kolkata"
          and meta.get("exchangeName") == ("BSE" if ticker.endswith(".BO") else "NSI")
          and meta.get("instrumentType") == ("INDEX" if index else "EQUITY"), "Incorrect Yahoo listing", 502)
    by_day = {}
    for ts, row in frame.iterrows():
        check(start <= ts.date() <= end and ts.second == 0 and 555 <= ts.hour*60+ts.minute < 930,
              "Out of session quote", 502)
        values = by_day.setdefault(ts.date(), [])
        t = int(ts.timestamp()*1000)
        value = round(float(row.Close)*100) if index else int(row.Volume)
        check((not values or values[-1][0]<t) and (value>0 if index else value>=0 and value==row.Volume),
              "Invalid minute sample", 502)
        values.append([t,value])
    return by_day


def capture(ticker, start, end):
    folder = config.MARKET_DIR/"replay-participation"/ticker
    folder.mkdir(exist_ok=True, parents=True)
    while start <= end:
        last = min(start+timedelta(days=6), end)
        paths = [folder/(d.isoformat()+".json") for i in range((last-start).days+1)
                 if (d:=start+timedelta(days=i)).weekday()<5]
        if any(not p.exists() for p in paths):
            for day, points in download(ticker,start,last).items():
                payload = dict(day=day.isoformat(),ticker=ticker,points=points)
                path = folder/(day.isoformat()+".json")
                body = canonical(dict(payload,digest=digest(payload)))
                if path.exists():
                    check(json.loads(path.read_text())==json.loads(body), "Conflicting sector or volume history",409)
                else:
                    with path.open("x",encoding="utf-8") as f:
                        f.write(body)
        start = last+timedelta(days=1)
    print(ticker, len(list(folder.glob("*.json"))), "sessions saved",flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start",type=date.fromisoformat)
    parser.add_argument("end",type=date.fromisoformat)
    parser.add_argument("tickers",nargs="+")
    args = parser.parse_args()
    if not args.start <= args.end < date.today():
        parser.error("Choose completed sessions")
    tickers = set()
    for name in args.tickers:
        symbol, _, venue = name.partition(".")
        if symbol not in SECTORS or venue not in ("NS","BO"):
            parser.error("Expected a supported Yahoo cash ticker")
        tickers.update((name, SECTORS[symbol][0]))
    for name in sorted(tickers):
        capture(name,args.start-timedelta(days=9),args.end)
