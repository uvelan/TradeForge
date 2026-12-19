"""Independent ledger check for the controlled native-currency, single-fill fixture.

Do not call paper_ledger._effect, the price conversion helpers or the account projector.
Reject other execution conventions explicitly.
"""
import hashlib
import json


def require(ok):
    if not ok:
        raise ValueError("Unreconciled qualification account")


def audit(events,account):
    holds,positions,closed = {},{},{}
    fills,commands,unpriced = set(),set(),set()
    previous = capital = currency = None
    stamp = -1
    for version,(pin,kind,raw) in enumerate(events,1):
        row = json.loads(raw)
        payload = json.dumps([kind,row],sort_keys=True,separators=(",",":"),allow_nan=False).encode()
        require(hashlib.sha256(payload).hexdigest()==pin and row["revision"]==version
                and row["previous"]==previous and row["command"] not in commands and row["stamp"]>=stamp)
        commands.add(row["command"])
        previous,stamp = pin,row["stamp"]
        action,data,out = row["action"],row["data"],row["outcome"]
        if action=="CREATE":
            require(version==1 and out["status"]=="CREATED")
            capital = cash = data["capital"]
            currency = data["currency"]
            require((currency,capital) in (("USD",1_000_000),("INR",10_000_000)))
            continue
        require(capital is not None)
        require(out["status"]!="REJECTED")
        if action=="RESERVE":
            key = out["reservation"]
            require(out["status"]=="RESERVED" and key not in holds and key not in positions and key not in closed
                    and data["side"] in ("BUY","SELL") and data["quantity"]>0)
            holds[key] = (data["quote"]["identity"],data["quantity"],1 if data["side"]=="BUY" else -1,
                          data["slippage"])
        elif action in ("CANCEL","EXPIRE"):
            require(holds.pop(data["reservation"],None) is not None and
                    out["status"]==("CANCELLED" if action=="CANCEL" else "EXPIRED"))
        elif action=="UNPRICE":
            require(data["reservation"] in positions and out["status"]=="UNPRICED")
            unpriced.add(data["reservation"])
        else:
            require(action=="FILL")
            key = data["reservation"]
            price,qty,fee = data["price"],data["quantity"],data["fee"]
            require(data["fill_id"] not in fills and type(fee) is int and fee>=0 and qty>0 and price>0)
            fills.add(data["fill_id"])
            if data["action"]=="ENTRY":
                require(key in holds and key not in positions and out["status"]=="OPEN")
                identity,size,direction,slip = holds.pop(key)
                require(size==qty)
                positions[key] = (identity,qty,direction,slip,price,fee)
                delta = -fee
            else:
                require(data["action"]=="EXIT" and key in positions and out["status"]=="CLOSED")
                identity,size,side,slip,entry,paid = positions.pop(key)
                unpriced.discard(key)
                require(size==qty)
                unit = 1000 if currency=="USD" else 1
                gross,residual = divmod(side*(price-entry)*qty,unit)
                require(residual==0)
                delta,direction = gross-fee,-side
                closed[key] = delta-paid
                require(out["episode_net"]==closed[key])
            quote = data["quote"]
            executable = quote["ask"]+slip if direction==1 else quote["bid"]-slip
            require(quote["identity"]==identity and price==executable
                    and out["cash_delta"]==delta==out["native_delta"])
            cash+=delta
    require(capital and account["head"]==previous and account["revision"]==len(commands)
            and account["account"]["currency"]==currency and account["cash"]==cash
            and account["native_net"][currency]==cash-capital and not account["unsettled"]
            and set(account["pending"])==holds.keys() and set(account["positions"])==positions.keys()
            and len(account["episodes"])==len(closed)
            and {p["reservation"]:p["native_net"] for p in account["episodes"]}==closed)
    for key,(identity,qty,side,_,entry,fee) in positions.items():
        stored = account["positions"][key]
        require(stored["unpriced"] is (key in unpriced) and stored["quantity"]==qty and stored["item"]["identity"]==identity
                and stored["side"]==side and stored["lots"]==[[entry,qty]] and stored["net"]==-fee)
    for key,(identity,qty,side,slip) in holds.items():
        hold = account["pending"][key]
        require(hold["remaining"]==qty and hold["item"]["identity"]==identity
                and hold["side"]==side and hold["slippage"]==slip)
    if not holds and not positions:
        require(account["capital_held"]==account["risk_held"]==0)
    elif not unpriced:
        require(account["capital_held"]>0 and account["risk_held"]>0)
    signature = hashlib.sha256(json.dumps(account,sort_keys=True,allow_nan=False).encode()).hexdigest()
    return dict(currency=currency,commands=len(commands),fills=len(fills),pending=len(holds),
                open=len(positions),closed=len(closed),net_minor=cash-capital,cash_minor=cash,
                ledger_head=previous,state_sha256=signature,unpriced=len(unpriced))
