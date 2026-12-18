"""Compare Indian cash batch signals with the native incremental paper evaluator."""
from .markets import forward, portfolio
from .markets.contracts import digest

MINUTE = 60_000


def _decision(side, at, reason, book):
    fill = next(iter(book["fills"]),None)
    blocked = [row["reason"] for row in book["blocked"]]
    return dict(decision={1:"BUY",-1:"SELL",0:"WAIT"}[side],decision_ms=at,
                price=fill["price"] if fill else None,fill_ms=fill["at"] if fill else None,scale=100,
                reason="FILLED" if fill else blocked[0] if blocked else "NO_FILL" if side else reason,
                blocked=blocked)


def _history(rules, venue, name, opening, rows, confirmed):
    # Use trade prints for the signal and only a later executable book for the price.
    bars = []
    for i in range(rules.window+1):
        stamp = opening + i*MINUTE
        part = [q for q in rows if stamp <= q["observed"] < stamp+MINUTE]
        prices = [q["last"] for q in part]
        bars.append([stamp,prices[0],max(prices),min(prices),prices[-1],
                     part[-1]["volume"]-sum(b[5] for b in bars)])
    trace = {}
    side = portfolio.signal(rules,bars,peers={},symbol=name,opening=opening,segment=opening,
                            trace=trace,legacy=False)
    book = portfolio.new(rules)
    if side:
        until = bars[-1][0]+2*MINUTE
        for q in rows:
            if (q["observed"] > confirmed and q["observed"] >= confirmed+rules.latency_ms
                    and q["received"] < until):
                capacity = max(0,q["sell_qty" if side>0 else "buy_qty"]-rules.queue_ahead) if rules.depth else None
                portfolio.enter(book,rules,venue,name,side,q["ask" if side>0 else "bid"],
                                q["observed"],capacity=capacity)
                break
    return _decision(side,confirmed,trace["reason"],book)


def _stream(rules, venue, name, opening, rows, confirmed):
    end = opening+375*MINUTE
    state = dict(book=portfolio.new(rules),version=5,venue=venue,opening=opening,start=opening,end=end,
                 segments=[[opening,end]],ignored=0,lanes={name:dict(bars=[],volume=0)})
    session = dict(state="RUNNING",started=opening,deadline=end)
    decision = None
    for q in rows:
        session["heartbeat"] = q["received"]
        forward.apply(state,rules,q,q["received"],session)
        lane = state["lanes"][name]
        if q["received"] == confirmed and decision is None:
            intent = lane.get("pending",{})
            decision = intent.get("side",0),intent.get("after",confirmed),lane["trace"]["reason"]
    return _decision(*decision,state["book"])


def compare(venue, name, rules, opening, rows, *, case):
    """One uninterrupted opening window, observed from zero cumulative volume.

    The input must end before the second decision. No overnight state or manual orders.
    Missing peers are a veto. This adapter never fabricates a comparison instrument.
    """
    if (venue not in ("NSE","BSE") or rules.manual_paper or opening % MINUTE
            or not rows or len(rows)>10000):
        raise ValueError("Unsupported cash sample")
    last, receipt, volume = opening-1,opening-1,0
    boundary = opening+(rules.window+1)*MINUTE
    minutes = set()
    for q in rows:
        ms, at = q["observed"],q["received"]
        if (q["symbol"] != name or q["quality"]!="OBSERVED" or not last < ms <= at < boundary+MINUTE
                or at < receipt or at-ms>10000 or at >= (ms//MINUTE+1)*MINUTE
                or type(q["volume"]) is not int or q["volume"]<volume
                or not all(type(q[k]) is int and q[k]>0 for k in ("bid","ask","last"))
                or q["bid"]>q["ask"] or (rules.depth and not all(type(q[k]) is int and q[k]>=0
                                                        for k in ("buy_qty","sell_qty")))):
            raise ValueError("Unusable cash observation")
        last,receipt,volume = ms,at,q["volume"]
        minutes.add(ms//MINUTE)
    if minutes != set(range(opening//MINUTE,boundary//MINUTE+1)):
        raise ValueError("Missing opening minute or confirmation")
    confirmed = next(q["received"] for q in rows if q["observed"]>=boundary)
    args = rules,venue,name,opening,rows,confirmed
    history,stream = _history(*args),_stream(*args)
    native = [history["reason"],stream["reason"]]
    if (any(g.pattern in ("SMT","PSP") for g in rules.gates()) and
            native == ["GATE_DATA_MISSING","STALE_OR_PEER_MISALIGNED"]):
        # This adapter has no peer leg. Preserve the two native vocabularies.
        history["reason"] = stream["reason"] = "MISSING_PEER"
    return dict(ref="cash/"+rules.signal,case=case,inputs=digest([venue,name,rules.model_dump(),opening,rows]),
                history=history,stream=stream,native_reasons=native)


def scenario(signal, *, depth=False, peer=False, flat=False):
    opening = 1770176700000  # 2026-02-04 09:15 IST
    rules = portfolio.Rules(capital=100000,risk=50,daily_loss=200,stop=30,reward=2,slots=4,
        slip=1,window=6,volume_pct=100,signal=signal,depth=depth,latency_ms=250,
        structure=[dict(pattern="SMT",minutes=1,lookback=3,comparison="PEER")] if peer else [])
    prices = [10000]*6 if signal!="TREND" else [9900]+[10000]*5
    prices += [10000 if flat else 10200,10205]
    rows = []
    for i,price in enumerate(prices):
        at = opening+i*MINUTE+1000
        rows.append(dict(symbol="ACME",observed=at,received=at+5,last=price,bid=price-5,ask=price+5,
                         quality="OBSERVED",volume=(i+1)*100,buy_qty=500,sell_qty=0 if depth else 500))
    for delay in (100,300):
        stamp = at + delay
        rows.append(dict(rows[7],observed=stamp,received=stamp+5,ask=10215 if delay==300 else 10210))
    return rules,opening,rows


def verify():
    results = []
    for venue in ("NSE","BSE"):
        for signal in ("RANGE","VWAP","TREND"):
            for label,kwargs in (("delayed",{}),("thin book",{"depth":True}),("near miss",{"flat":True}),
                                 ("missing peer",{"peer":True})):
                rules,opening,rows = scenario(signal,**kwargs)
                results.append(compare(venue,"ACME",rules,opening,rows,case=f"{venue} {label}"))
    return results
