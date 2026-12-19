"""Synthetic examples with a shared decision and distinct later observations."""
from . import candidate_example, shadow_review
from .markets.contracts import check, digest


def example(case):
    check(case in ("MISSED_WINNER","AVOIDED_LOSS","FILL_FAILURE","UNKNOWN","BREAKEVEN"),"Unknown exercise")
    trial = candidate_example.make("INDIA",True)
    sample = trial["sample"]
    cut = sample["cut"]
    now = cut["assessment"]["at_ms"]
    identity = cut["item"]["identity"]
    plan = dict(identity=identity,venue="NSE",side="BUY",quantity=10,decision_ms=now,latency_ms=250,
                expires_ms=now+30000,close_ms=now+300000,deadline_ms=now+330000,
                stop=10105,target=10505,cost=10,tick_size=5,max_spread=15,slip=0,min_rr_bps=20000)
    sample.update(status="BLOCKED",reason="WIN_TARGET_REACHED",
                  shadow=dict(version="NEXT_QUOTE_5M_V1",plans={"BUY":plan},deadline_ms=plan["deadline_ms"]))
    def quote(seq,bid,ask,size):
        stamp = now+seq*1000
        return dict(identity=identity,seq=seq,kind="QUOTE",observed_ms=stamp,received_ms=stamp,
                    bid=bid,ask=ask,buy_qty=size,sell_qty=size)
    quotes = [quote(1,10200,10205,2 if case=="FILL_FAILURE" else 100)]
    if case!="UNKNOWN":
        mark = {"MISSED_WINNER":10505,"AVOIDED_LOSS":10105}.get(case,10215)
        quotes.append(quote(2,mark,mark+5,100))
    if case=="BREAKEVEN":
        quotes[-1].update(observed_ms=plan["close_ms"],received_ms=plan["close_ms"])
    return dict(mode="SYNTHETIC",order_authority=False,parent=sample["parent"],scale=100,
                symbol=sample["symbol"],venue="NSE",decision_ms=now,deadline_ms=plan["deadline_ms"],
                original=sample["status"],blocked=sample["reason"],quote_digest=digest(quotes),
                observations=len(quotes),actual=dict(status="NO_LINKED_RESERVATION",fills=[],source="PAPER"),
                **shadow_review.grade(trial,quotes))
