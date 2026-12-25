"""Replay-only estimates in paise or cents. Never a broker invoice."""
import json

from . import config, portfolio_risk
from .markets.contracts import check, digest
from .markets.portfolio import rounded


def spreads(session):
    path = config.MARKET_DIR/"replay-spreads"/(session["id"]+".json")
    if session["venue"] != "FX" or not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    proof = payload.pop("digest", None)
    check(payload["session"] == session["id"] and digest(payload) == proof, "Invalid spread evidence", 409)
    bars = {b[0]: b for b in session["bars"]}
    result = {}
    for t, first, last in payload["quotes"]:
        check(t in bars and t <= first[0] <= last[0] < t+60000
              and first[1] == bars[t][1] and last[1] == bars[t][4]
              and first[2] >= first[1] and last[2] >= last[1], "Spread and bid data disagree", 409)
        result[t] = (first[2]-first[1], last[2]-last[1])
    return result


def india(venue, buy, sell):
    """Intraday estimate per round trip. Prorate STT to paise for small trades."""
    brokerage = sum(min(2000, rounded(x*3, 10000)) for x in (buy, sell))
    exchange = rounded((buy+sell)*(307 if venue == "NSE" else 375), 10_000_000)
    sebi = rounded(buy+sell, 1_000_000)
    return dict(brokerage=brokerage, exchange=exchange, sebi=sebi,
                gst=rounded((brokerage+exchange+sebi)*18, 100),
                stamp=rounded(buy*3, 100000), stt=rounded(sell, 4000))


def costs(venue, side, opening, closing, quantity, entry_spread=None, exit_spread=None):
    if venue != "FX":
        buy, sell = (opening, closing) if side == "BUY" else (closing, opening)
        return india(venue, buy*quantity, sell*quantity)
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 0:
        raise ValueError("quantity must be a nonnegative integer")
    for name, value in (("entry_spread", entry_spread), ("exit_spread", exit_spread)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            raise ValueError(f"{name} must be a nonnegative integer")
    raw_spread = entry_spread if side == "BUY" else exit_spread
    spread = 10 if raw_spread is None else raw_spread
    # Same commission assumption as the paper desk. One pip only when no quote exists.
    # For USD-quoted FX pairs, 1 point (1e-5) * 1,000 units = 1 cent; round up fractional cents.
    return dict(commission=2*portfolio_risk.fee(dict(fee_cents_per_lot=350), quantity),
                spread=(spread*quantity+999)//1000)


def attach(venue, events, quotes, quantity, horizon):
    for e in events:
        if "opening" not in e:
            continue
        t, opening = e["at"], e["opening"]
        entry = quotes.get(t, (None, None))[0]
        if e.get("exit_reason", "time") == "time":
            exit_spread = quotes.get(t+(horizon-1)*60000, (None, None))[1]
        else:
            exit_spread = quotes.get(t+horizon*60000, (None, None))[0]
        e["charges"] = costs(venue, e["side"], opening, e["closing"], quantity, entry, exit_spread)
        # Reserve from the entry snapshot only. Future exit prices must never affect admission.
        e["reserve"] = sum(costs(venue, e["side"], opening, opening, quantity, entry, entry).values())
        if venue == "FX":
            e["spread_source"] = "MT5" if (entry if e["side"] == "BUY" else exit_spread) is not None else "1 pip estimate"
