"""Save verified warm-up data for an offline timeframe comparison.

python -m scripts.replay_context TARGET_SESSION_JSON PREVIOUS_SESSION_JSON
"""
import argparse
import json
from datetime import date, timedelta
from pathlib import Path

from research_backend.app import config
from research_backend.app.markets import daily_adapters, daily_history, history
from research_backend.app.markets.contracts import canonical, digest


# Both exchanges closed for Guru Nanak Jayanti. The daily calendar handles
# NSE, but BSE otherwise reports every missing weekday as a potential gap.
# https://www.moneycontrol.com/news/business/stocks/stock-market-holiday-today-bse-nse-to-remain-closed-for-guru-nanak-jayanti-14087316.html
VERIFIED_CLOSURES = {("BSE", "2026-11-24")}


def missing_sessions(req, start, end, bars):
    return [day for day in daily_history.gaps(req, start, end, bars)
            if (req.venue, day) not in VERIFIED_CLOSURES]


def saved(path):
    return history.read(json.loads(path.read_text(encoding="utf-8"))["id"])


def capture(session, previous):
    day = date.fromisoformat(session["day"])
    start = day - timedelta(days=day.weekday()+7)
    end = day - timedelta(days=1)
    if any(session[k] != previous[k] for k in ("venue", "symbol", "source", "basis", "scale", "provider")):
        raise ValueError("Warm-up must use the same instrument and feed")
    req = daily_history.History(venue=session["venue"], symbol=session["symbol"],
                                start=start.isoformat(), end=end.isoformat())
    if session["provider"] == "MT5":
        bars, meta = daily_adapters.mt5(req, start, end)
        if session["source"] != meta["exchange"]:
            raise ValueError("MT5 feed changed")
    elif session["provider"] == "YAHOO" and req.venue != "FX":
        frame, meta, _ = daily_history.fetch(req, start, end)
        bars = daily_history.checked_bars(req, frame, meta, start, end)
    else:
        raise ValueError("Expected Yahoo cash or MT5 bid session")
    if not bars or bars[-1]["date"] != previous["day"] or missing_sessions(req, start, end, bars):
        raise ValueError("Incomplete daily warm-up or incorrect previous session")
    daily = [[b["date"], *(round(b[k]*session["scale"]) for k in ("open","high","low","close"))]
             for b in bars]
    data = dict(session=session["id"], previous=previous["id"], daily=daily)
    folder = config.MARKET_DIR/"replay-context"
    folder.mkdir(exist_ok=True)
    path = folder/(session["id"]+".json")
    body = canonical(dict(data, digest=digest(data)))
    if path.exists():
        if path.read_text(encoding="utf-8") != body:
            raise ValueError("Saved warm-up changed")
    else:
        with path.open("x", encoding="utf-8") as f:
            f.write(body)
    print(session["venue"], session["symbol"], len(daily), daily[0][0], daily[-1][0], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("previous", type=Path)
    args = parser.parse_args()
    capture(saved(args.target), saved(args.previous))
