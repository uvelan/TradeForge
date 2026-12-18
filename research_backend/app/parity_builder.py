"""Schema 2 M1 market-order parity. All prices are USD points, one point = 1/100000."""
from . import automation_source, automation_template, forward_engine, portfolio_risk, portfolio_tape
from . import strategy_definitions
from .markets.contracts import digest
from .strategy_evaluation_budget import deadline

MINUTE = 60000
LIMITS = dict(capital_cents=1_000_000,trade_bps=50,portfolio_bps=100,daily_bps=200,drawdown_bps=500,
              leverage=10,spread_points=30,slippage_points=1,fee_cents_per_lot=350)


def _result(trace, known, fill, rejected):
    side = trace["entry_intent"]["direction"] if trace.get("entry_intent") else None
    return dict(decision={"LONG":"BUY","SHORT":"SELL"}.get(side,"WAIT"),decision_ms=known,
                price=fill["price"] if fill else None,fill_ms=fill["ms"] if fill else None,scale=100000,
                reason="FILLED" if fill else rejected or ("NO_FILL" if side else trace["state"]),
                native_reason=trace.get("reason"),
                qualification=trace.get("trigger_activated_at"),reference=trace.get("reference_price"))


def _historical(model, version, spec, quotes, known, cutoff):
    # Batch input contains a later publication window. Only the sealed BID prefix
    # can enter the evaluator. Re-arm on exactly the terminal close.
    first = version["first"]
    rec = dict(recording_id=spec["request"]["recording"],version_id=version["version_id"],
               fingerprint=version["fingerprint"],london=False,feed_id=spec["feed"],until_ms=spec["until"])
    symbol = version["order"]["symbol"]
    minutes = {symbol:{}}
    for q in quotes:
        if q["ms"] < cutoff:
            portfolio_tape.add_bar(minutes[symbol].setdefault(q["ms"]//MINUTE,{}),q)
    after = None
    for stamp in range(first,cutoff+1,MINUTE):
        trace = automation_source.evaluate(model,rec,minutes,version["start"]//1000,first//1000,
                                           stamp//1000,deadline(),after)
        if trace["terminal"]:
            after = stamp//1000
    fill = rejected = None
    if trace["state"] == "TRIGGER_QUALIFIED":
        order = version["order"]
        expiry = min(spec["until"]-1, known+order["expiry_seconds"]*1000)
        quote = next((q for q in quotes if known < q["ms"] <= expiry), None)
        if quote:
            if quote["ask"]-quote["bid"] <= LIMITS["spread_points"]:
                fill = dict(ms=quote["ms"],price=portfolio_risk.execution_price(order,quote,LIMITS))
            else:
                rejected = "Spread cap exceeded"
    return _result(trace,known,fill,rejected)


def _stream(version, spec, quotes, known, cutoff):
    symbol = version["order"]["symbol"]
    state = forward_engine.initial(spec)
    desk = forward_engine.Desk("verification",state,spec)
    cursor = iter(quotes)
    current = next(cursor,None)
    for stamp in range(version["first"],cutoff+1,MINUTE):
        while current and current["ms"] < stamp:
            portfolio_tape.observe(state,current)
            state["quotes"][symbol] = current
            current = next(cursor,None)
        desk.observed = stamp + (known-cutoff)
        desk.minute(stamp)
        forward_engine.fence_submissions(state,desk.events,desk.observed)
        if stamp != cutoff and state["orders"]:
            raise ValueError("An earlier qualification needs its own replay prefix")
    trace = next(e["trace"] for e in reversed(desk.events) if e["kind"]=="DECISION")
    while current and symbol in state["orders"]:
        desk.clock(current["ms"])
        state["quotes"][symbol] = current
        if symbol in state["orders"]:
            desk.match(current)
        current = next(cursor,None)
    rejected = next((e["reason"] for e in desk.events if e["kind"] in ("REJECT","CANCEL")),None)
    return _result(trace,desk.observed,next((e for e in desk.events if e["kind"]=="ENTRY"),None),rejected)


def compare(raw, start, cutoff, known, quotes, *, case, ref):
    """A continuous one-symbol M1 cut with a single candidate and recorded confirmation."""
    checked = strategy_definitions.validate_definition(raw)
    pin = checked["configuration_fingerprint"]
    model = automation_source.validate(dict(definition=raw,status=raw["status"],configuration_fingerprint=pin))
    order,caps = portfolio_tape.instructions(model)
    symbol = order["symbol"]
    if (model.instruments.comparison or order["kind"]!="MARKET" or start%MINUTE or cutoff%MINUTE
            or model.timeframes.trigger!="M1" or model.timeframes.context!="M1" or not quotes
            or not cutoff+2000 <= known < cutoff+MINUTE or cutoff-start>60*MINUTE):
        raise ValueError("Expected a single-symbol confirmed M1 market entry")
    prior = start-1
    for q in quotes:
        if (q["symbol"]!=symbol or not prior < q["ms"] < cutoff+MINUTE or not 0 < q["bid"] <= q["ask"]
                or not all(type(q[k]) is int for k in ("ms","bid","ask","ordinal"))
                or q["ms"]-prior > forward_engine.GAP):
            raise ValueError("Discontinuous or invalid tape")
        prior = q["ms"]
    first = start+automation_source.warmup_minutes(model)*MINUTE
    if first>cutoff or not any(cutoff-forward_engine.GAP <= q["ms"] < cutoff for q in quotes):
        raise ValueError("Insufficient evidence")
    version = dict(version_id=pin,definition=checked["definition"],order=order,caps=caps,
                   fingerprint=pin,start=start,first=first)
    end = cutoff+MINUTE
    config = dict(command_id="parity-sample",name="Recorded simulation",symbols=[symbol],start_ms=start,
                  end_ms=end,limits=LIMITS,versions=[pin])
    spec = dict(config=config,request=dict(recording="a"*32),feed="synthetic",versions=[version],
                anchors={symbol:quotes[0]},until=end,attempt=1,through=0,commit=start)
    return dict(ref=ref,case=case,inputs=digest([raw,config,cutoff,known,quotes]),
                history=_historical(model,version,spec,quotes,known,cutoff),
                stream=_stream(version,spec,quotes,known,cutoff))


def scenario(*, fill=True, mitigation=True, wide=False):
    start = 1577959200000
    bars = [(99,100,97,99)]*8+[(100,108,100,108),(106,110,105,109),
                                 (105,106,103,104) if mitigation else (109,110,108,109)]
    quotes = []
    def add(ms, bid):
        quotes.append(dict(symbol="EURUSD",ms=ms,bid=bid,ask=bid+20,ordinal=0))
    for minute,bar in enumerate(bars):
        for i,price in enumerate(bar):
            add(start+minute*MINUTE+i*15000,price*1000)
    cutoff = start+len(bars)*MINUTE
    known = cutoff+2000
    add(cutoff+1,104100)
    add(known,104200)
    if fill:
        add(known+1,104300)
        if wide:
            quotes[-1]["ask"] += 40
    return automation_template.starter(),start,cutoff,known,quotes


def verify():
    return [compare(*scenario(**params),case=case,ref="forward/mt5-gap") for case,params in
            (("Published retest",{}),("Same batch only",dict(fill=False)),("No retest",dict(mitigation=False)),
             ("Spread withdrawal",dict(wide=True)))]
