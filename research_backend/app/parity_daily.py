"""Daily, long-only entry adapter for dated synthetic session boundaries."""
from datetime import UTC, date, datetime, timedelta

from .markets import daily_engine
from .markets.contracts import digest


def compare(market, rules, rows, *, case):
    """Compare the last closed-day transition and optional next open with the full study."""
    scale = {"INDIA":100,"FX":100000}[market]
    warm = rules.slow + int(rules.method=="BREAKOUT")
    if len(rows) not in (warm,warm+1):
        raise ValueError("Use the first eligible decision and at most one later session")
    last, prior = 0, date.min
    for bar in rows:
        current = date.fromisoformat(bar["date"])
        if not (current > prior and current.isoformat()==bar["date"]
                and last < bar["open_ms"] < bar["close_ms"] and 0 < bar["low"] <=
                min(bar["open"],bar["close"]) <= max(bar["open"],bar["close"]) <= bar["high"]):
            raise ValueError("Session sequence or prices are invalid")
        last,prior = bar["close_ms"],current
    states = daily_engine.positions(rows,rules)
    study = daily_engine.simulate(rows,states,rules,0,len(rows))
    expected = bool(states[warm])
    fill = next(iter(study["trades"]),None)
    known = rows[warm-1]["close_ms"]
    source = dict(id=digest(rows[:warm]),data={"bars":rows[:warm]})
    entered = daily_engine.signal(source,rules,warm-1)["status"] == "ENTER"
    def evidence(active, stamp, price):
        return dict(decision="BUY" if active else "WAIT",decision_ms=known,fill_ms=stamp,scale=scale,
                    price=round(price*scale) if price else None,
                    reason="FILLED" if price else "NO_FILL" if active else "FLAT")
    reference = evidence(expected, next(r["open_ms"] for r in rows if r["date"]==fill["entry"]) if fill else None,
                         fill["buy"] if fill else None)
    stamp = price = None
    if entered and len(rows)>warm:
        quote = rows[warm]["open"]
        candidate = quote*(1+(rules.slippage_bps+rules.spread_bps/2)/10000)
        amount = candidate*rules.lot/(quote if rules.account=="USD" else 1)
        if amount+max(rules.minimum,amount*rules.fee_bps/10000) <= rules.capital*rules.allocation/100:
            stamp,price = rows[warm]["open_ms"],candidate
    return dict(ref="daily/"+market+"/"+rules.method,case=case,inputs=digest([market,rules.model_dump(),rows]),
                history=reference,stream=evidence(entered,stamp,price))


def fixture(market, rules):
    # These are explicit test sessions, never exchange eligibility evidence.
    day = datetime(2026,2,2,tzinfo=UTC)
    rows = []
    warm = rules.slow+int(rules.method=="BREAKOUT")
    while len(rows)<=warm:
        i = len(rows)
        start = day+timedelta(hours=3,minutes=45) if market=="INDIA" else day
        end = start+timedelta(minutes=375 if market=="INDIA" else 1260)
        base = 100 if market=="INDIA" else 1
        price = base*(1 if i<warm-1 else 1.04 if i==warm-1 else 1.07)
        rows.append(dict(date=day.date().isoformat(),open_ms=int(start.timestamp())*1000,
                         close_ms=int(end.timestamp())*1000,open=price,high=price,low=price,close=price))
        day += timedelta(days=3 if day.weekday()==4 else 1)
    return rows


def verify():
    cases = []
    for market in ("FX","INDIA"):
        for method in ("SMA","BREAKOUT"):
            rules = daily_engine.Rules(method=method)
            rows = fixture(market,rules)
            cases.append(compare(market,rules,rows,case="Next session open"))
            cases.append(compare(market,rules,rows[:-1],case="Closed day only"))
            unchanged = rows[-3]["close"]
            rows[-2].update(open=unchanged,high=unchanged,low=unchanged,close=unchanged)
            cases.append(compare(market,rules,rows,case="No transition"))
    return cases
