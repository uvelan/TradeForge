"""Predeclare both sides from the eligible observation before reading any future quote."""
from . import paper_orders

VERSION = "NEXT_QUOTE_5M_V1"


def freeze(sample, item, lane):
    now = sample["cut"]["assessment"]["at_ms"]
    end = sample["end_ms"]
    cutoff = end-sample["cutoff_before_ms"]
    expiry = min(cutoff,now+sample["expiry_ms"])
    close = min(end-sample["close_before_ms"], now+300_000)
    deadline = min(end-1,close+30_000)
    result = dict(version=VERSION,plans={},deadline_ms=deadline,reason=None)
    if not now+sample["latency_ms"] < expiry <= close < deadline:
        return dict(result,reason="OUTSIDE_WINDOW",deadline_ms=now)
    tick,qty = item["tick_size"],lane.quantity
    slip = tick*lane.slip_ticks
    for side in (["BUY","SELL"] if item["venue"]=="FX" else ["BUY"]):
        sign = 1 if side=="BUY" else -1
        entry = (sample["ask"] if sign==1 else sample["bid"])+sign*slip
        stop = entry-sign*tick*lane.stop_ticks
        target = entry+sign*tick*lane.target_ticks
        if min(stop,target)<=slip or max(stop,target)+slip>10**12:
            continue
        # Same conservative per-side bound as the paper proposal. Round up once per unit.
        bound = max(sum(paper_orders.charges(lane,item,direction,price,qty).values())
                    for direction,price in ((sign,entry),(-sign,stop-sign*slip),(-sign,target-sign*slip)))
        fee = (2*bound*sample["scale"]+100*qty-1)//(100*qty)
        result["plans"][side] = dict(identity=lane.identity,venue=item["venue"],side=side,quantity=qty,
            decision_ms=now,latency_ms=sample["latency_ms"],expires_ms=expiry,close_ms=close,
            deadline_ms=deadline,stop=stop,target=target,cost=2*slip+fee,tick_size=tick,
            slip=slip,min_rr_bps=sample["min_rr_bps"],
            queue_ahead=lane.queue_ahead,max_spread=tick*lane.max_spread_ticks,
            source_id=sample["stream"]["source_id"],after_seq=sample["stream"]["seq"])
    return result
