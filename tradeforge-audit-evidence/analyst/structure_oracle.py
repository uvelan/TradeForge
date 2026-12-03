"""Independent strict pivot, structure, order-block and liquidity cases."""
from collections import deque
from decimal import Decimal as D
from event_oracle import bar, cutoff
from oracle import dump, read_market, utc


def replay(rows, source, tie, pool_bps):
    local = deque(maxlen=7)
    recent = {}
    status = "UNCONFIRMED"
    pivots, breaks, pools, blocks = [], [], [], []
    active_pools = []
    for i,candle in enumerate(rows):
        local.append(i)
        reset = False
        this_breaks = []
        for side,pivot in list(recent.items()):
            if pivot["consumed"]:
                continue
            up = side=="high"
            sign = 1 if up else -1
            price = pivot["price"]
            close = sign*(candle["close"]-price)
            wick = sign*(candle[side]-price)
            direction = "BULLISH" if up else "BEARISH"
            opposing = status in ("BULLISH","BEARISH") and status!=direction
            protected = pivot["label"]==("LH" if up else "HL")
            kind = None
            if close>0:
                kind = "CHOCH" if opposing and protected else "COUNTERTREND_BREAK" if opposing else "BOS"
                reset |= opposing
                pivot["consumed"] = True
            elif wick>0 and pivot.get("candidate") is None:
                kind = "COUNTERTREND_CANDIDATE" if opposing else "WICK_CANDIDATE"
                pivot["candidate"] = True
            elif wick<=0 and pivot.get("candidate"):
                kind = "WICK_INVALIDATED"
                pivot["candidate"] = False
            if kind:
                this_breaks.append({"kind":kind,"direction":direction,"state_before":status,"level":price,
                                    "pivot":bar(rows[pivot["index"]]),"pivot_available":pivot["available"],
                                    "break":bar(candle),"available":cutoff(rows,i)})
        breaks.extend(this_breaks)
        for event in this_breaks:
            if event["kind"] not in ("BOS","CHOCH"):
                continue
            sign=1 if event["direction"]=="BULLISH" else -1
            block = next((r for r in reversed(rows[max(0,i-20):i]) if sign*(r["open"]-r["close"])>0),None)
            if block is None:
                continue
            modes = {}
            for geometry,lo,hi in (("wick",block["low"],block["high"]),
                                   ("body",min(block["open"],block["close"]),max(block["open"],block["close"]))):
                for mode in ("wick","close"):
                    events, deepest = [], D(0)
                    for j,seen in enumerate(rows[i+1:],i+1):
                        value = seen["close"] if mode=="close" else seen["low" if sign==1 else "high"]
                        depth = ((hi-value) if sign==1 else (value-lo))/(hi-lo)
                        if depth<0:
                            continue
                        no_overlap = seen["high"]<lo or seen["low"]>hi
                        invalid_close = seen["close"]<lo if sign==1 else seen["close"]>hi
                        if not no_overlap:
                            deepest = max(deepest,min(D(1),depth))
                        state = ("gap-through" if no_overlap else "invalidated" if invalid_close else
                                 "fully mitigated" if deepest==1 else "partially mitigated" if deepest else "touched")
                        events.append({"state":state,"depth":deepest,"available":cutoff(rows,j),"source":bar(seen)})
                        if state in ("gap-through","invalidated","fully mitigated"):
                            break
                    modes[geometry+"-"+mode] = {"low":lo,"high":hi,"revisions":events}
            blocks.append({"break":event,"origin":bar(block),"modes":modes,
                           "eligible_with_choch_off":event["kind"]=="BOS"})
        if reset:
            recent.clear()
            local.clear()
            local.append(i)
            status="NEUTRAL"
        for pool in list(active_pools):
            if len(pool["pivots"])<2:
                continue
            high = pool["side"]=="high"
            sign=1 if high else -1
            values=[p["price"] for p in pool["pivots"]]
            outer,inner=(max(values),min(values)) if high else (min(values),max(values))
            c,w=sign*candle["close"],sign*candle[pool["side"]]
            crossing = ("BROKEN" if c>sign*outer else "SWEPT" if w>sign*outer and c<sign*inner
                        else "SWEEP_CANDIDATE" if w>sign*outer and not pool["candidate"] else None)
            if crossing:
                pool["events"].append({"state":crossing,"available":cutoff(rows,i),"source":bar(candle)})
                pool["candidate"]=True
                if crossing!="SWEEP_CANDIDATE":
                    active_pools.remove(pool)

        if len(local)!=7:
            continue
        center = local[3]
        batch=[]
        for side in ("high","low"):
            f = side if source=="wick" else "close"
            value = rows[center][f]
            sign=1 if side=="high" else -1
            strict_left = all(sign*(value-rows[j][f])>0 for j in list(local)[:3])
            right = all(sign*(value-rows[j][f])>(-D("0.000000001") if tie=="earliest" else 0) for j in list(local)[4:])
            if not (strict_left and right):
                continue
            prior = recent.get(side)
            label = ("UNCLASSIFIED" if not prior else "EH" if value==prior["price"] and side=="high" else
                     "EL" if value==prior["price"] else
                     ("HH" if value>prior["price"] else "LH") if side=="high" else
                     ("HL" if value>prior["price"] else "LL"))
            candidate={"index":center,"pivot":bar(rows[center]),"price":value,"side":side,"label":label,
                       "confirmed_bar":bar(candle),"available":cutoff(rows,i),"consumed":False}
            recent[side]=candidate
            batch.append(candidate)
            pivots.append(candidate.copy())
            eligible=[p for p in active_pools if p["side"]==side and abs(p["pivots"][0]["price"]-value)
                      <= p["pivots"][0]["price"] *pool_bps/10000]
            group=min(eligible,key=lambda x:abs(x["pivots"][0]["price"]-value)) if eligible else None
            if group is None:
                group={"side":side,"pivots":[],"events":[],"candidate":False}
                active_pools.append(group)
                pools.append(group)
            if group["pivots"] and (center-group["pivots"][-1]["index"]<2 or len(group["pivots"])==16):
                continue
            group["pivots"].append(candidate.copy())
            group["events"].append({"state":"ACTIVE" if len(group["pivots"])>=2 else "FORMING",
                                    "available":cutoff(rows,i),"source":bar(candle)})
        if not batch or status in ("BULLISH","BEARISH"):
            continue
        labels=tuple(recent.get(s,{}).get("label","UNCLASSIFIED") for s in ("high","low"))
        if "UNCLASSIFIED" not in labels:
            status=("BULLISH" if labels==("HH","HL") and len(batch)==1 else
                    "BEARISH" if labels==("LH","LL") and len(batch)==1 else "NEUTRAL")
    return {"pivots":pivots,"breaks":breaks,"blocks":blocks,"pools":pools}


if __name__=="__main__":
    market,_=read_market()
    rows=[r for r in market["EURUSD"] if utc(r["time"]).startswith("2026-11-13")]
    dump("structure-expectations.json",{
        "WICK-STRICT-5BPS":replay(rows,"wick","strict",D(5)),
        "WICK-STRICT-1BPS":replay(rows,"wick","strict",D(1)),
        "CLOSE-STRICT-5BPS":replay(rows,"close","strict",D(5)),
        "WICK-EARLIEST-5BPS":replay(rows,"wick","earliest",D(5)),
    })
