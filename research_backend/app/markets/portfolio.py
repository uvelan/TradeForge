"""Chronological, shared-capital paper execution in paise. No broker dependency."""

from typing import Literal

from pydantic import Field, model_validator

from . import history, tape
from .contracts import Input, check


class Condition(Input):
    field: Literal["return_bps","range_bps","volume_pct","distance_vwap_bps","efficiency_pct"]
    op: Literal["gt","lt","gte","lte"]
    threshold: int = Field(ge=-100000,le=100000)


class Rules(Input):
    signal: Literal["RANGE","VWAP","TREND"] = "RANGE"
    side: Literal["BUY","SELL","BOTH"] = "BOTH"
    capital: int = Field(ge=1000, le=100000000)
    risk: int = Field(ge=1, le=200)
    daily_loss: int = Field(ge=1, le=2000)
    stop: int = Field(ge=1, le=2000)
    reward: int = Field(ge=1, le=10)
    slots: int = Field(ge=1, le=12)
    slip: int = Field(ge=0, le=10000)
    window: int = Field(ge=5, le=60)
    volume_pct: int = Field(ge=100, le=1000)
    trailing: bool = False
    partial: bool = False
    filters: list[Condition] = Field(default_factory=list,max_length=12)


class Run(Input):
    ids: list[str] = Field(min_length=1, max_length=500)
    rules: Rules
    holdout: str = ""

    @model_validator(mode="after")
    def validate_ids(self):
        if any(len(i) != 64 for i in self.ids) or len(set(self.ids)) != len(self.ids):
            raise ValueError("Expected unique saved session digests")
        return self


def rounded(value, divisor):
    return (value + divisor//2)//divisor


def fees(venue, buy, amount):
    # Model v1. Round each component per fill to paise, STT to rupees.
    brokerage = min(2000, rounded(amount * 3, 10000))
    exchange = rounded(amount * (307 if venue == "NSE" else 375), 10000000)
    sebi = rounded(amount, 1000000)
    return dict(brokerage=brokerage, exchange=exchange, sebi=sebi,
                gst=rounded((brokerage + exchange + sebi)*18, 100),
                stamp=rounded(amount*3, 100000) if buy else 0,
                stt=0 if buy else 100 * rounded(amount, 400000))


def new(rules):
    return dict(cash=rules.capital*100, initial=rules.capital*100, day_net=0, peak=rules.capital*100,
                drawdown=0, positions={}, fills=[], closed=[], blocked=[], halted=False, used=[])


def signal(r, bars, count=None):
    n = len(bars) if count is None else count
    if n <= r.window:
        return 0
    last = bars[n-1]
    preceding = bars[n-r.window-1:n-1]
    if any(b[0] != last[0] - (r.window-i)*60000 for i,b in enumerate(preceding)):
        return 0
    vol = sum(b[5] for b in preceding)
    if not vol or last[5]*100*r.window < vol*r.volume_pct:
        return 0
    close = last[4]
    vwap = sum((b[2]+b[3]+b[4])*b[5] for b in preceding)
    direction = (close*3*vol > vwap) - (close*3*vol < vwap)
    if direction == 0 or r.side != "BOTH" and direction != (1 if r.side == "BUY" else -1):
        return 0
    if r.filters:
        import operator
        base = preceding[0][4]
        move = close-base
        travel = sum(abs(a[4]-b[4]) for a,b in zip(preceding,preceding[1:])) + abs(close-preceding[-1][4])
        features = {
            "return_bps": (move*10000,base),
            "range_bps": ((last[2]-last[3])*10000,close),
            "volume_pct": (last[5]*100*r.window,vol),
            "distance_vwap_bps": ((close*3*vol-vwap)*10000,vwap),
            "efficiency_pct": (abs(move)*100,travel),
        }
        ops = {"gt":operator.gt,"lt":operator.lt,"gte":operator.ge,"lte":operator.le}
        for rule in r.filters:
            a,b = features[rule.field]
            if b<=0 or not ops[rule.op](a,b*rule.threshold):
                return 0
    if r.signal == "RANGE":
        reference = bars[:r.window]
        hit = close > max(b[2] for b in reference) if direction > 0 else close < min(b[3] for b in reference)
    elif r.signal == "VWAP":
        hit = direction * (preceding[-1][4]*3*vol - vwap) <= 0
    else:
        fast = sum(b[4] for b in preceding[-5:]) * r.window
        slow = sum(b[4] for b in preceding) * 5
        hit = direction * (fast-slow) > 0 and direction*(close-preceding[-1][4]) > 0
    return direction if hit else 0


def daily_floor(book, rules):
    return book["initial"] * rules.daily_loss // 10000


def enter(book, r, venue, symbol, side, opening, at):
    if not side or book["halted"] or symbol in book["used"]:
        return
    positions = book["positions"]
    if len(positions) >= r.slots:
        return
    entry = opening + side*r.slip
    distance = (entry*r.stop + 9999)//10000
    stop = entry - side*distance
    target = entry + side*distance*r.reward
    if min(entry, stop, target) <= r.slip:
        return
    reserved = sum(pos["quantity"]*pos["entry"] for pos in positions.values())
    risk = sum(pos["risk"] for pos in positions.values())
    cap = min(book["cash"]*r.risk//10000, daily_floor(book,r) + min(0,book["day_net"]) - risk)
    free = min(book["cash"]//r.slots, book["cash"]-reserved)
    def budget(n):
        purchase = sum(fees(venue, side>0, entry*n).values())
        sale = sum(fees(venue, side<0, (stop-side*r.slip)*n).values())
        return entry*n+purchase, n*(distance+r.slip)+purchase+sale
    low, high = 0, min(1000000, max(0, free//entry))
    while low < high:
        mid = (low+high+1)//2
        gross, loss = budget(mid)
        if gross <= free and loss <= cap:
            low = mid
        else:
            high = mid - 1
    book["used"].append(symbol)
    if not low:
        book["blocked"].append(dict(symbol=symbol, at=at, reason="BUDGET"))
        return
    charges = fees(venue,side>0,entry*low)
    paid = sum(charges.values())
    book["cash"] -= paid
    book["day_net"] -= paid
    positions[symbol] = dict(symbol=symbol, side=side, entry=entry, quantity=low, stop=stop, target=target,
                             risk=budget(low)[1], distance=distance, opened=at, net=-paid, reduced=False)
    book["fills"].append(dict(symbol=symbol, at=at, side=side, quantity=low, price=entry,
                              fees=charges, reason="ENTRY", net=-paid))


def close(book,r,venue,symbol,at,price,reason,qty=None):
    p = book["positions"][symbol]
    side = p["side"]
    n = qty or p["quantity"]
    fill = price - side*r.slip
    check(fill>0, "Invalid exit price after slippage")
    charges = fees(venue, side<0, fill*n)
    net = (fill-p["entry"])*n*side - sum(charges.values())
    for key in ("cash","day_net"):
        book[key] += net
    p["quantity"] -= n
    p["net"] += net
    book["fills"].append(dict(symbol=symbol, at=at, side=-side, quantity=n, price=fill,
                              fees=charges, reason=reason, net=net))
    if p["quantity"] == 0:
        book["closed"].append(dict(symbol=symbol, at=at, opened=p["opened"], net=p["net"],
                                   risk=p["risk"], reason=reason))
        del book["positions"][symbol]
    book["peak"] = max(book["peak"], book["cash"])
    book["drawdown"] = max(book["drawdown"], book["peak"]-book["cash"])
    if book["day_net"] <= -daily_floor(book,r):
        book["halted"] = True


def manage(book,r,venue,symbol,bar,last=False,force=False):
    pos = book["positions"].get(symbol)
    if not pos:
        return
    at, opening, high, low, end, _ = bar
    side, stop, target = pos["side"], pos["stop"], pos["target"]
    worst, best = (low,high) if side>0 else (high,low)
    args = book,r,venue,symbol,at
    if force:
        close(*args, opening, "HALT")
    elif side*(opening-stop)<=0:
        close(*args,opening,"STOP_GAP")
    elif side*(opening-target)>=0:
        close(*args,target,"TARGET")
    elif side*(worst-stop)<=0:
        close(*args,stop,"STOP")
    elif side*(best-target)>=0:
        close(*args,target,"TARGET")
    elif last:
        close(*args,end,"SESSION_END")
    else:
        if r.partial and not pos["reduced"] and pos["quantity"]>=2 and (best-pos["entry"])*side>=pos["distance"]:
            close(*args,pos["entry"]+side*pos["distance"],"HALF",pos["quantity"]//2)
            pos["reduced"] = True
        if r.trailing:
            pos["stop"] = side*max(side*stop, side*best-pos["distance"])


def metrics(book):
    closed = book["closed"]
    count = len(closed)
    return dict(trades=count,wins=sum(t["net"]>0 for t in closed),
                net=book["cash"]-book["initial"] if not book["positions"] else None,
                expectancy=round(sum(t["net"] for t in closed)/count,2) if count else None,
                fees=sum(sum(f["fees"].values()) for f in book["fills"]), drawdown=book["drawdown"],
                open=len(book["positions"]), blocked=len(book["blocked"]))


def load_sessions(run):
    from collections import defaultdict
    sessions = defaultdict(dict)
    venue = None
    for key in sorted(run.ids):
        day = history.read(key)
        check(day["venue"] in ("NSE","BSE") and day["basis"]=="TRADE", "Use cash-equity M1 trade history")
        check(not venue or venue == day["venue"], "Run exchanges separately")
        venue = day["venue"]
        group = sessions[day["day"]]
        check(day["symbol"] not in group, "Duplicate instrument day",409)
        check(not day["missing"] and day["through"] == day.get("end",day["start"]+375*60000),
              "Complete sessions required for " + day["symbol"] + " " + day["day"])
        check(all(b[0]==day["start"]+i*60000 for i,b in enumerate(day["bars"])), "Non-contiguous session")
        group[day["symbol"]] = day["bars"]
    if run.holdout:
        check(min(sessions)<run.holdout<=max(sessions) and run.holdout in sessions,
              "Choose a held-out session after the first day")
    return venue,sessions


def simulate(run,venue,sessions):
    r = run.rules
    books = {}
    rows = []
    for day, group in sorted(sessions.items()):
        period = "holdout" if run.holdout and day>=run.holdout else "development"
        book = books.setdefault(period,new(r))
        book.update(day_net=0, used=[], halted=False)
        symbols = sorted(group)
        first = group[symbols[0]]
        check(all(len(g)==len(first) and g[0][0]==first[0][0] for g in group.values()), "Different session boundaries")
        for i in range(len(first)):
            # All entries are sized before the high or low of this minute is examined.
            halt = book["halted"]
            if i >= r.window + 1 and i < len(first)-1 and not halt:
                for s in symbols:
                    if s not in book["used"]:
                        bar = group[s][i]
                        enter(book,r,venue,s,signal(r,group[s],i),bar[1],bar[0])
            for s in symbols:
                manage(book,r,venue,s,group[s][i],i==len(first)-1,halt)
        check(not book["positions"], "Unresolved session risk",409)
        rows.append(dict(day=day, period=period, net=book["day_net"], balance=book["cash"],
                         halted=book["halted"], symbols=symbols))
    return dict(version=2, venue=venue, request=run.model_dump(),
        periods={key:dict(summary=metrics(value), **value) for key,value in books.items()}, days=rows)


def backtest(run):
    return tape.report("PORTFOLIO",simulate(run,*load_sessions(run)))


def select_strategy(run):
    check(run.holdout and len(run.ids)<=100,"Use a holdout date and at most 100 sessions for discovery")
    venue,sessions=load_sessions(run)
    training={day:group for day,group in sessions.items() if day<run.holdout}
    scores=[]
    for signal_name in ("RANGE","VWAP","TREND"):
        for window in (10,15,30):
            rules=run.rules.model_copy(update=dict(signal=signal_name,window=window))
            candidate=run.model_copy(update={"rules":rules})
            summary=simulate(candidate,venue,training)["periods"]["development"]["summary"]
            scores.append(dict(signal=signal_name,window=window,summary=summary,
                               score=summary["net"]-summary["drawdown"] if summary["trades"]>=3 else None))
    eligible=[row for row in scores if row["score"] is not None]
    check(eligible,"No candidate has three closed development trades. Expand the sample.")
    best=max(eligible,key=lambda row:row["score"])
    selected=run.rules.model_copy(update=dict(signal=best["signal"],window=best["window"]))
    result=simulate(run.model_copy(update={"rules":selected}),venue,sessions)
    return tape.report("PORTFOLIO",dict(result,selection=scores))
