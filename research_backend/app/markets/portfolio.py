"""Chronological, shared-capital paper execution in paise. No broker dependency."""

from typing import Literal
from datetime import date, datetime
from .structure import Structure, matches
from .contracts import IST

from pydantic import Field, model_validator

from . import history, tape
from .contracts import Input, canonical, check, digest


class Condition(Input):
    field: Literal["return_bps","range_bps","volume_pct","distance_vwap_bps","efficiency_pct"]
    op: Literal["gt","lt","gte","lte"]
    threshold: int = Field(ge=-100000,le=100000)


class Tariff(Input):
    # Parts per ten million of turnover, except GST (percent) and brokerage cap (paise).
    start: str
    end: str
    venue: Literal["NSE","BSE"]
    reference: str = Field(pattern=r"^https://[^ ]+$",max_length=512)
    brokerage: int = Field(ge=0,le=100000)
    cap: int = Field(ge=0,le=100000)
    exchange: int = Field(ge=0,le=100000)
    sebi: int = Field(ge=0,le=100000)
    stamp: int = Field(ge=0,le=100000)
    stt: int = Field(ge=0,le=100000)
    gst: int = Field(ge=0,le=100)

    @model_validator(mode="after")
    def dates(self):
        if date.fromisoformat(self.start)>date.fromisoformat(self.end) or any(
            date.fromisoformat(d).isoformat()!=d for d in (self.start,self.end)):
            raise ValueError("Invalid tariff interval")
        return self


class Group(Input):
    op: Literal["AND","OR"]
    children: list["Group | Structure"] = Field(min_length=1,max_length=8)

    def leaves(self, depth=1):
        if depth>4:
            raise ValueError("At most four group levels")
        for node in self.children:
            if isinstance(node,Group):
                yield from node.leaves(depth+1)
            else:
                yield node

    def evaluate(self, test):
        results=[x.evaluate(test) if isinstance(x,Group) else test(x) for x in self.children]
        return all(results) if self.op=="AND" else any(results)


class Rules(Input):
    screen_id: str | None = Field(default=None, pattern='^[a-f0-9]{64}$', exclude_if=lambda v:v is None)
    expression: Group | None = None
    invalidation: Group | None = None
    manual_paper: bool = False
    latency_ms: int = Field(default=0,ge=0,le=60000)
    sector_limit_bps: int = Field(default=10000,ge=1,le=10000)
    sectors: dict[str,str] = Field(default_factory=dict,max_length=500)
    queue_ahead: int = Field(default=0,ge=0,le=1000000)

    def gates(self):
        return [*self.structure,*(g for tree in (self.expression,self.invalidation)
                                  if tree for g in tree.leaves())]

    @model_validator(mode="after")
    def complexity(self):
        if len(self.gates())>24:
            raise ValueError("At most 24 structure conditions")
        if any(not k or not v or len(v)>60 for k,v in self.sectors.items()):
            raise ValueError("Invalid sector assignment")
        if self.sector_limit_bps<10000 and not self.sectors:
            raise ValueError("Provide dated sector assignments before limiting exposure")
        if self.queue_ahead and not self.depth:
            raise ValueError("Queue assumptions require depth")
        return self

    structure: list[Structure] = Field(default_factory=list,max_length=8)
    tariffs: list[Tariff] = Field(default_factory=list,max_length=64)
    depth: bool = False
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


def saved_version(venue,rules,requested=None):
    from .. import db
    import json
    if requested:
        row=db.one("SELECT payload FROM cash_rule WHERE id=? AND venue=?",(requested,venue))
        check(row,"Strategy does not belong to this venue",409)
        body=json.loads(row["payload"])
        check(digest(body)==requested and body["venue"]==venue and Rules.model_validate(body["rules"])==rules,
              "Saved strategy changed. Save a revision or run the edited draft.",409)
        return requested
    # Match by full canonical settings. Edits never inherit a saved identity.
    row=db.one("""SELECT id,payload FROM cash_rule WHERE venue=? AND json_extract(payload,'$.rules')=?
                  ORDER BY rowid DESC LIMIT 1""",(venue,canonical(rules.model_dump())))
    if row:
        check(digest(json.loads(row["payload"]))==row["id"],"Changed strategy receipt",409)
        return row["id"]
    return None


class Run(Input):
    rule_id: str | None = Field(default=None,pattern="^[a-f0-9]{64}$")
    ids: list[str] = Field(min_length=1, max_length=500)
    rules: Rules
    holdout: str = ""
    registry_id: str | None = Field(default=None,pattern="^[a-f0-9]{64}$")
    membership: str | None = Field(default=None,pattern="^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_ids(self):
        if any(len(i) != 64 for i in self.ids) or len(set(self.ids)) != len(self.ids):
            raise ValueError("Expected unique saved session digests")
        return self


def rounded(value, divisor):
    return (value + divisor//2)//divisor


def tariff(rules,venue,at):
    if not rules.tariffs:
        return None
    day=datetime.fromtimestamp(at/1000,IST).date().isoformat()
    choices=[t for t in rules.tariffs if t.venue==venue and t.start<=day<=t.end]
    check(len(choices)==1,"Missing or ambiguous fee schedule for "+day,409)
    return choices[0]


def fees(venue, buy, amount, schedule=None):
    if schedule:
        def charge(rate):
            return rounded(amount*rate,10_000_000)
        brokerage=min(schedule.cap,charge(schedule.brokerage))
        exchange,sebi=charge(schedule.exchange),charge(schedule.sebi)
        return dict(brokerage=brokerage,exchange=exchange,sebi=sebi,
            gst=rounded((brokerage+exchange+sebi)*schedule.gst,100),
            stamp=charge(schedule.stamp) if buy else 0,
            stt=0 if buy else 100*rounded(amount*schedule.stt,1_000_000_000))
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


def signal(r, bars, count=None, peers=None, symbol=None, opening=None, segment=None,*,trace=None,legacy=False,eligible=None):
    def finish(reason,direction=0):
        if trace is not None:
            trace.update(reason=reason,side=direction)
        return direction
    n = len(bars) if count is None else count
    if n <= r.window:
        return finish("WARMUP")
    last = bars[n-1]
    preceding = bars[n-r.window-1:n-1]
    if any(b[0] != last[0] - (r.window-i)*60000 for i,b in enumerate(preceding)):
        return finish("GAP")
    vol = sum(b[5] for b in preceding)
    if not vol or last[5]*100*r.window < vol*r.volume_pct:
        return finish("VOLUME")
    close = last[4]
    vwap = sum((b[2]+b[3]+b[4])*b[5] for b in preceding)
    direction = (close*3*vol > vwap) - (close*3*vol < vwap)
    if direction == 0 or r.side != "BOTH" and direction != (1 if r.side == "BUY" else -1):
        return finish("SIDE_OR_VWAP")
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
                return finish("FILTER")
    if r.signal == "RANGE":
        reference = bars[:r.window]
        if opening is not None and any(b[0]!=opening+i*60000 for i,b in enumerate(reference)):
            return finish("OPENING_MISSING")
        hit = close > max(b[2] for b in reference) if direction > 0 else close < min(b[3] for b in reference)
    elif r.signal == "VWAP":
        hit = direction * (preceding[-1][4]*3*vol - vwap) <= 0
    else:
        fast = sum(b[4] for b in preceding[-5:]) * r.window
        slow = sum(b[4] for b in preceding) * 5
        hit = direction * (fast-slow) > 0 and direction*(close-preceding[-1][4]) > 0
    if not hit:
        return finish("BASE_SIGNAL")
    checks=[]
    def test(rule):
        value=matches(rule,direction,bars,n,peers,symbol,segment or opening,
                      missing=False if legacy else None)
        checks.append(value)
        return value
    required=all([test(rule) for rule in r.structure])
    expression=not r.expression or r.expression.evaluate(test)
    invalidated=r.invalidation and r.invalidation.evaluate(test)
    if trace is not None:
        trace["gates"]=checks
    if None in checks:
        return finish("GATE_DATA_MISSING")
    if not required or not expression:
        return finish("STRUCTURE")
    if invalidated:
        return finish("INVALIDATED")
    if r.screen_id and eligible is not True:
        return finish("GATE_DATA_MISSING" if eligible is None else "SCREEN_EXCLUDED")
    return finish("SIGNAL",direction)


def daily_floor(book, rules):
    return book["initial"] * rules.daily_loss // 10000


def enter(book, r, venue, symbol, side, opening, at, capacity=None):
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
    if r.sector_limit_bps<10000:
        check(symbol in r.sectors,"Missing sector mapping for "+symbol,409)
        sector_gross=sum(pos["quantity"]*pos["entry"] for s,pos in positions.items()
                         if r.sectors.get(s)==r.sectors[symbol])
        free=min(free,book["initial"]*r.sector_limit_bps//10000-sector_gross)
    schedule=tariff(r,venue,at)
    def budget(n):
        purchase = sum(fees(venue, side>0, entry*n,schedule).values())
        sale = sum(fees(venue, side<0, (stop-side*r.slip)*n,schedule).values())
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
    if capacity is not None and capacity < low:
        book["blocked"].append(dict(symbol=symbol,at=at,reason="DEPTH",unfilled=low-capacity))
        low=capacity
    if not low:
        book["blocked"].append(dict(symbol=symbol, at=at, reason="BUDGET"))
        return
    charges = fees(venue,side>0,entry*low,schedule)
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
    charges = fees(venue, side<0, fill*n,tariff(r,venue,at))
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


def manage(book,r,venue,symbol,bar,last=False,force=False,capacity=None):
    pos = book["positions"].get(symbol)
    if not pos:
        return
    at, opening, high, low, end, _ = bar
    side, stop, target = pos["side"], pos["stop"], pos["target"]
    worst, best = (low,high) if side>0 else (high,low)
    args = book,r,venue,symbol,at
    def exit_at(price, reason, qty=None):
        intended=qty or pos["quantity"]
        filled=intended if capacity is None else min(capacity,intended)
        if filled:
            close(*args,price,reason,filled)
        if filled<intended:
            pos["waiting"]=[reason,intended-filled]
        else:
            pos.pop("waiting",None)

    if force:
        exit_at(opening,"HALT")
    elif pos.get("waiting") and pos["waiting"][0]!="HALF":
        exit_at(opening,*pos["waiting"])
    elif side*(opening-stop)<=0:
        exit_at(opening,"STOP_GAP")
    elif side*(opening-target)>=0:
        exit_at(target,"TARGET")
    elif side*(worst-stop)<=0:
        exit_at(stop,"STOP")
    elif side*(best-target)>=0:
        exit_at(target,"TARGET")
    elif pos.get("waiting"):
        exit_at(opening,*pos["waiting"])
    elif last:
        exit_at(end,"SESSION_END")
    else:
        if r.partial and not pos["reduced"] and pos["quantity"]>=2 and (best-pos["entry"])*side>=pos["distance"]:
            exit_at(pos["entry"]+side*pos["distance"],"HALF",pos["quantity"]//2)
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
    check(not run.rules.manual_paper,"Manual paper decisions require a recording",409)
    check(not run.rules.depth and not run.rules.latency_ms,"Latency and displayed size require forward observations",409)
    providers = {}
    membership=None
    listings={}
    if run.registry_id:
        register=tape.saved(run.registry_id)
        check("listings" in register,"Choose listing evidence",409)
        for row in register["listings"]:
            listings.setdefault((row["venue"],row["symbol"]),[]).append(row)
    if run.membership:
        membership=tape.saved(run.membership)
        check("intervals" in membership,"Select a membership receipt",409)
    for key in sorted(run.ids):
        day = history.read(key)
        check(run.rules.sector_limit_bps==10000 or day["symbol"] in run.rules.sectors,
              "Missing sector classification",409)
        if any(g.pattern in ("SMT","PSP") for g in run.rules.gates()):
            check(providers.setdefault(day["day"],day["provider"])==day["provider"],
                  "SMT requires the same provider on both instruments",409)
        check(day["venue"] in ("NSE","BSE") and day["basis"]=="TRADE", "Use cash-equity M1 trade history")
        check(not venue or venue == day["venue"], "Run exchanges separately")
        venue = day["venue"]
        if run.registry_id:
            listing=next((r for r in listings.get((venue,day["symbol"]),[]) if r["start"]<=day["day"]
                         and (not r["end"] or day["day"]<r["end"])),None)
            check(listing and day["provider"]=="UPSTOX" and day["source"]==venue+"_EQ|"+listing["isin"],
                  "Session has no matching dated ISIN evidence",409)
        if membership:
            check(venue=="NSE" and any(a<=day["day"] and (not b or day["day"]<b)
                  for a,b,_ in membership["intervals"].get(day["symbol"],[])),
                  "Membership not established for "+day["symbol"]+" "+day["day"],409)
        group = sessions[day["day"]]
        check(day["symbol"] not in group, "Duplicate instrument day",409)
        check(not day["missing"] and day["through"] == day.get("end",day["start"]+375*60000),
              "Complete sessions required for " + day["symbol"] + " " + day["day"])
        ranges=day.get("segments",[[day["start"],day["through"]]])
        check([b[0] for b in day["bars"]]==[t for a,b in ranges for t in range(a,b,60000)],
              "Non-contiguous session")
        group[day["symbol"]] = day["bars"]
    if run.holdout:
        check(min(sessions)<run.holdout<=max(sessions) and run.holdout in sessions,
              "Choose a held-out session after the first day")
    if run.rule_id:
        saved_version(venue,run.rules,run.rule_id)
    return venue,sessions


def research_gate(rules, venue, symbol, opening):
    if not rules.screen_id:
        return None
    from .fundamentals import eligible_at
    return eligible_at(rules.screen_id,venue,symbol,opening)


def replay_signal(source,version,index,comparisons):
    from .. import db
    import json
    row=db.one("SELECT payload FROM cash_rule WHERE id=?",(version,))
    check(row,"Unknown strategy version",404)
    body=json.loads(row["payload"])
    check(digest(body)==version,"Strategy digest mismatch",409)
    rules=Rules.model_validate(body["rules"])
    check(not rules.manual_paper,"Choose an automatic rule for historical replay",409)
    data=history.read(source)
    check(body["venue"]==data["venue"] and data["basis"]=="TRADE","Incompatible price series",409)
    check(0<=index<len(data["bars"]),"Choose a closed minute")
    bars=data["bars"][:index+1]
    cutoff=bars[-1][0]+60000
    peers={}
    for key in comparisons:
        peer=history.read(key)
        check(all(peer.get(k)==data.get(k) for k in ("day","venue","provider","basis","start","segments"))
              and peer["symbol"] not in peers and peer["symbol"]!=data["symbol"],"Incompatible peer evidence",409)
        peers[peer["symbol"]]=[b for b in peer["bars"] if b[0]<cutoff]
    names={g.comparison for g in rules.gates() if g.pattern in ("SMT","PSP")}
    check(names==set(peers),"Include exactly the configured peers",409)
    aligned=all([b[0] for b in p]==[b[0] for b in bars] for p in peers.values())
    segment=next((a for a,b in data.get("segments",[]) if a<cutoff<=b),data["start"])
    trace=dict(reason="PEER_MISALIGNED")
    direction=signal(rules,bars,None,peers,data["symbol"],data["start"],segment,trace=trace,
                     eligible=research_gate(rules,data["venue"],data["symbol"],data["start"])) if aligned else 0
    status="BUY" if direction==1 else "SELL" if direction==-1 else "NO_SIGNAL"
    if trace["reason"] in ("GAP","GATE_DATA_MISSING") or not aligned or len(bars)<=rules.window or (rules.signal=="RANGE" and bars[0][0]!=data["start"]):
        status="INSUFFICIENT_DATA"
    return dict(source=source,version=version,index=index,cutoff=cutoff,peers=comparisons,
                status=status,trace=trace,clock="HISTORICAL_CLOSE",strict_receipts=False,routing=False)


def simulate(run,venue,sessions):
    r = run.rules
    books = {}
    rows = []
    for day, group in sorted(sessions.items()):
        period = "holdout" if run.holdout and day>=run.holdout else "development"
        book = books.setdefault(period,new(r))
        book.update(day_net=0, used=[], halted=False)
        symbols = sorted(group)
        eligible={s:research_gate(r,venue,s,group[s][0][0]) for s in symbols}
        tariff(r,venue,group[symbols[0]][0][0])
        check(all(x.comparison in group and len(group)>1 for x in r.gates() if x.pattern in ("SMT","PSP")),
              "Missing same-day SMT comparison",409)
        first = group[symbols[0]]
        check(all(len(g)==len(first) and g[0][0]==first[0][0] for g in group.values()), "Different session boundaries")
        check(all([b[0] for b in series]==[b[0] for b in first] for series in group.values()),
              "Different exchange breaks",409)
        segment=first[0][0]
        decisions={s:[] for s in symbols}
        offset=len(book["closed"])
        for i in range(len(first)):
            resumed=i>0 and first[i][0]!=first[i-1][0]+60000
            if resumed:
                segment=first[i][0]
            # All entries are sized before the high or low of this minute is examined.
            halt = book["halted"]
            if not resumed and i >= r.window + 1 and i < len(first)-1 and not halt:
                for s in symbols:
                    if s not in book["used"]:
                        bar = group[s][i]
                        trace={}
                        side=signal(r,group[s],i,group,s,first[0][0],segment,trace=trace,eligible=eligible[s])
                        decisions[s].append([i,trace["reason"],side,trace.get("gates")])
                        enter(book,r,venue,s,side,bar[1],bar[0])
            for s in symbols:
                manage(book,r,venue,s,group[s][i],i==len(first)-1,halt)
        check(not book["positions"], "Unresolved session risk",409)
        rows.append(dict(day=day, period=period, net=book["day_net"], balance=book["cash"],
                         halted=book["halted"], symbols=symbols,decisions=decisions,
                         by_symbol={s:sum(c["net"] for c in book["closed"][offset:] if c["symbol"]==s)
                                    for s in symbols}))
    return dict(version=4, venue=venue, request=run.model_dump(),
        universe="Reconstructed membership subset" if run.membership else "Selected instruments, survivorship unknown",
        periods={key:dict(summary=metrics(value), **value) for key,value in books.items()}, days=rows)


def backtest(run):
    result=simulate(run,*load_sessions(run))
    result["matching_version"]=saved_version(result["venue"],run.rules,run.rule_id)
    return tape.report("PORTFOLIO",result)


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
    derived=run.model_copy(update={"rules":selected,"rule_id":run.rule_id if selected==run.rules else None})
    result=simulate(derived,venue,sessions)
    result["development_parent"]=run.rule_id
    return tape.report("PORTFOLIO",dict(result,selection=scores,matching_version=saved_version(venue,selected,derived.rule_id)))
