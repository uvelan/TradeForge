"""Pure paper holdings reducer. Sessions use raw prices, balances use native minor units."""
from datetime import date
from math import gcd

from .markets.contracts import check, digest


def empty():
    return dict(as_of=None, cash={}, assets={}, positions={}, orders={}, unsettled=[],
                actions={}, filings={}, exceptions=[])


def require(ok, message="Paper holdings failed reconciliation"):
    check(ok, message, 409)


def amount(asset, units, price):
    cents, remainder = divmod(units*price*100,asset["price_scale"])
    require(not remainder, "Value cannot be represented in native minor units")
    return cents


def asset_for(state, e):
    for asset in state["assets"].values():
        if asset["venue"]==e.venue and asset["symbol"]==e.symbol:
            return asset
    return None


def positions(state, asset):
    return [p for p in state["positions"].values() if p["identity"]==asset["identity"]]


def quantity(p):
    return sum(l["quantity"] for l in p["lots"])


def cost(p):
    return sum(l["cost"] for l in p["lots"])


def key(asset, horizon):
    return asset["identity"]+"/"+horizon


def reserved(state, currency):
    orders = sum(order["reserved"] for order in state["orders"].values() if order["currency"]==currency)
    carry = sum(p["carry"] for p in state["positions"].values() if p["currency"]==currency)
    return orders+carry


def available(state, currency):
    return state["cash"][currency]["balance"]-reserved(state,currency)


def effect(e, reason, *, asset=None, currency=None, quantity=None, price=None, amount=None, **more):
    return dict(kind=e.kind, day=e.day, reason=reason, symbol=asset["symbol"] if asset else None,
                currency=asset["currency"] if asset else currency, quantity=quantity, price=price,
                price_scale=asset["price_scale"] if asset else None, amount=amount, **more)


def _advance(state, day):
    require(day>=state["as_of"], "Earlier dates require a separate simulation")
    for p in state["positions"].values():
        if p["horizon"]=="SWING" and state["assets"][p["identity"]]["status"]=="ACTIVE":
            require(p["next_day"]>=day, "Enter the missing swing session before advancing")
    require(all(o["due"]>=day for o in state["orders"].values()),
            "Supply the next eligible session or cancel pending instructions first")
    remaining = []
    for claim in state["unsettled"]:
        if day >= claim["due"]:
            state["cash"][claim["currency"]]["balance"] += claim["amount"]
        else:
            remaining.append(claim)
    state.update(as_of=day, unsettled=remaining)


def _signal(state, e, due):
    identity = digest([e.venue, e.isin or e.symbol])
    asset = asset_for(state,e)
    if asset is None:
        require(identity not in state["assets"], "Use the current symbol for this listing")
        asset = dict(identity=identity, venue=e.venue, symbol=e.symbol, isin=e.isin,
                     currency=e.currency, price_scale=e.scale, mark=None, mark_day=None, adjusted_close=None,
                     session=None, signal_day=None, quantities={}, status="ACTIVE")
        state["assets"][identity] = asset
    require(asset["identity"]==identity and asset["status"]=="ACTIVE", "Listing changed or unresolved")
    require(not any(p["next_day"]==e.day for p in positions(state,asset)) and
            not any(o["identity"]==identity and o["due"]==e.day for o in state["orders"].values()),
            "Enter this instrument's opening session before creating a closing signal")
    anchor = key(asset,e.horizon)
    require(anchor not in state["orders"], "An instruction is already pending for this horizon")
    if e.period=="W1":
        require(date.fromisoformat(due).isocalendar()[:2] != date.fromisoformat(e.day).isocalendar()[:2],
                "Weekly decisions require the last session of the week")
    p = state["positions"].get(anchor)
    reserve = 0
    if e.side=="SELL":
        require(p and e.quantity<=quantity(p), "Sale exceeds the available holding")
    else:
        require(not p or e.horizon=="INVEST", "A swing position is already open")
        reserve = amount(asset,e.quantity,e.limit)+e.fee
        require(available(state,e.currency)>=reserve, "Insufficient settled cash for this reservation")
    state["orders"][anchor] = dict(e.model_dump(), identity=identity, currency=e.currency,
                                    reserved=reserve, due=due)
    asset["signal_day"] = e.day
    return effect(e, "RESERVED" if reserve else "SALE_PENDING", asset=asset,
                  quantity=e.quantity, price=e.limit, reserved=reserve)


def _buy(state, e, asset, order, price):
    horizon, units = order["horizon"], order["quantity"]
    anchor = key(asset,horizon)
    total = amount(asset,units,price)+order["fee"]
    require(total<=order["reserved"])
    account = state["cash"][asset["currency"]]
    account["balance"] -= total
    account["fees"] += order["fee"]
    p = state["positions"].setdefault(anchor, dict(identity=asset["identity"], currency=asset["currency"],
        horizon=horizon, lots=[], stop=order["stop"], trail=order["trail"], max_sessions=order["max_sessions"],
        financing_per_day=order["financing_per_day"], sessions=0, carry=0, review_date=None, next_day=None))
    p["lots"].append(dict(key=order["key"], day=e.day, quantity=units, cost=total, raw_price=price,
                          raw_quantity=units, fee=order["fee"], basis_units=units, basis_cost=total))
    p["review_date"] = order["review_date"]
    return effect(e, "BUY_FILLED", asset=asset, quantity=units, price=price, amount=-total,
                  fee=order["fee"], horizon=horizon)


def _fifo(p, units):
    """Cumulative floor on the disposed portion, with all remainder in the surviving lot."""
    before = cost(p)
    while units:
        lot = p["lots"][0]
        take = min(units,lot["quantity"])
        units -= take
        lot["quantity"] -= take
        if not lot["quantity"]:
            p["lots"].pop(0)
        else:
            sold = lot["basis_units"]-lot["quantity"]
            lot["cost"] = lot["basis_cost"] - lot["basis_cost"]*sold//lot["basis_units"]
    return before-cost(p)


def _sell(state, e, asset, p, units, price, fee, due, reason):
    account = state["cash"][asset["currency"]]
    net = amount(asset,units,price)-fee
    require(net>=0, "Sale fee exceeds gross proceeds")
    basis = _fifo(p,units)
    account["fees"] += fee
    account["realized"] += net-basis
    if asset["venue"]=="FX":
        account["balance"] += net
    elif net:
        state["unsettled"].append(dict(kind="SALE", currency="INR", due=due, amount=net, ref=e.key))
    if not p["lots"]:
        del state["positions"][key(asset,p["horizon"])]
    return effect(e, reason, asset=asset, quantity=units, price=price, amount=net, basis=basis,
                  fee=fee, realized=net-basis, horizon=p["horizon"])


def _finance(state, asset, p, day):
    p["carry"] = 0
    if asset["venue"]!="FX":
        return 0
    nights = (date.fromisoformat(day)-date.fromisoformat(asset["session"])).days
    value = nights*p["financing_per_day"]*(quantity(p)//1000)
    account = state["cash"]["USD"]
    account["balance"] += value
    account["financing"] += value
    return value


def _session(state, e, asset, due):
    require(asset and asset["status"]=="ACTIVE", "No eligible listing for this session")
    require(asset["session"]!=e.day and asset["signal_day"]!=e.day,
            "A session must precede its closing signal and can only be recorded once")
    effects = []
    financing = 0
    for horizon in ("SWING","INVEST"):
        anchor = key(asset,horizon)
        p = state["positions"].get(anchor)
        order = state["orders"].pop(anchor,None)
        require(not order or order["due"]==e.day, "The instruction targets a different session")
        if p and horizon=="SWING":
            require(p["next_day"]==e.day, "Missing or unexpected swing session")
            financing = _finance(state,asset,p,e.day)
            reason = ("STOP_GAP" if e.open<=p["stop"] else "EVENT_EXIT" if e.event_risk else
                      "TIME_EXIT" if p["sessions"]>=p["max_sessions"] else None)
            if reason:
                effects.append(_sell(state,e,asset,p,quantity(p),e.open,e.exit_fee,due,reason))
                continue
        if order:
            buy = order["side"]=="BUY"
            price = (e.ask or e.open) if buy else e.open
            reject = ("EVENT_RISK" if buy and e.event_risk else
                      "STOP_ALREADY_CROSSED" if buy and order["stop"] and e.open<=order["stop"] else
                      "LIMIT_MISSED" if (price>order["limit"] if buy else price<order["limit"]) else None)
            if reject:
                effects.append(effect(e,reject,asset=asset,horizon=horizon))
            elif buy:
                effects.append(_buy(state,e,asset,order,price))
            else:
                reason = "PARTIAL_SALE" if order["quantity"] < quantity(p) else "SOLD"
                effects.append(_sell(state,e,asset,p,order["quantity"],price,order["fee"],due,reason))
        p = state["positions"].get(anchor)
        if p and horizon=="SWING":
            # A stop already active at the open wins. A trailing change using
            # today's close can only affect a subsequent session.
            if e.low<=p["stop"]:
                effects.append(_sell(state,e,asset,p,quantity(p),p["stop"],e.exit_fee,due,"STOP"))
                continue
            if p["trail"]:
                p["stop"] = max(p["stop"],e.close-p["trail"])
            p["sessions"] += 1
            p["next_day"] = due
            if asset["venue"]=="FX":
                nights = (date.fromisoformat(due)-date.fromisoformat(e.day)).days
                hold = max(0,-p["financing_per_day"])*nights*(quantity(p)//1000)
                if hold>available(state,"USD"):
                    effects.append(_sell(state,e,asset,p,quantity(p),e.close,e.exit_fee,due,"CARRY_LIMIT"))
                else:
                    p["carry"] = hold
    asset.update(session=e.day, mark=e.close, mark_day=e.day, adjusted_close=e.adjusted_close)
    asset["quantities"][e.day] = sum(quantity(p) for p in positions(state,asset))
    if not effects:
        effects.append(effect(e,"HELD",asset=asset,price=e.close))
    return dict(effects[-1], effects=effects, financing=financing)


def apply_event(state, e, evidence):
    """Apply one already-validated event to a transaction-local state."""
    if e.kind=="OPEN":
        require(not state["cash"], "This simulation already exists")
        state["as_of"] = e.day
        for code,value in (("INR",e.inr),("USD",e.usd)):
            state["cash"][code] = dict(currency=code, initial=value, balance=value, fees=0,
                                       dividends=0, realized=0, financing=0, exchanged=0)
        return effect(e,"OPENED")
    require(state["cash"], "Open a paper simulation first")
    _advance(state,e.day)
    if e.kind=="ADVANCE":
        return effect(e,"DAY_ADVANCED")
    if e.kind=="CONVERT":
        dest = "INR" if e.source=="USD" else "USD"
        numerator, denominator = e.rate_num,e.rate_den
        if e.source=="INR":
            numerator,denominator = denominator,numerator
        credit = e.amount*numerator//denominator
        debit = e.amount+e.fee
        require(credit>0 and available(state,e.source)>=debit, "Insufficient settled funds or inexact conversion")
        for code,change in ((e.source,-debit),(dest,credit)):
            account = state["cash"][code]
            account["balance"] += change
            account["exchanged"] += change
        state["cash"][e.source]["fees"] += e.fee
        return effect(e,"CONVERTED",currency=e.source,amount=-debit,credit=credit,destination=dest)
    if e.kind=="SIGNAL":
        return _signal(state,e,evidence["next"])
    asset = asset_for(state,e)
    require(asset, "Unknown paper instrument")
    if e.kind=="CANCEL":
        order = state["orders"].pop(key(asset,e.horizon),None)
        require(order, "No pending instruction")
        return effect(e,"CANCELLED",asset=asset)
    if e.kind=="SESSION":
        return _session(state,e,asset,evidence["next"])
    from .holdings_actions import apply_action
    return apply_action(state,asset,e,evidence)


def _safe(n):
    require(type(n) is int and abs(n)<=2**53-1, "Paper amount exceeds the supported exact range")
    return n


def summary(state):
    """Reconcile independently of the rendered P&L, on both import and replay."""
    rows, accounts = [], []
    for p in state["positions"].values():
        asset = state["assets"][p["identity"]]
        units, basis = _safe(quantity(p)), _safe(cost(p))
        require(units>0 and basis>0)
        for lot in p["lots"]:
            require(0<lot["quantity"]<=lot["basis_units"] and
                    lot["cost"]==lot["basis_cost"] -
                    lot["basis_cost"]*(lot["basis_units"]-lot["quantity"])//lot["basis_units"])
        divisor = gcd(basis, units)
        mark = asset["mark"]
        unrealized = _safe(amount(asset,units,mark)-basis) if mark is not None else None
        rows.append(dict(p, venue=asset["venue"], symbol=asset["symbol"], isin=asset["isin"],
                         status=asset["status"], quantity=units, cost=basis, mark=mark, mark_day=asset["mark_day"],
                         adjusted_close=asset["adjusted_close"], price_scale=asset["price_scale"], unrealized=unrealized,
                         review_due=bool(p["review_date"] and p["review_date"]<=state["as_of"]),
                         average_cost=dict(numerator=basis//divisor, denominator=units//divisor)))
    for code,a in state["cash"].items():
        pending = sum(c["amount"] for c in state["unsettled"] if c["currency"]==code)
        assets = [r for r in rows if r["currency"]==code]
        require(available(state,code)>=0 and pending>=0)
        require(a["balance"]+pending+sum(r["cost"] for r in assets) ==
                a["initial"]+a["realized"]+a["financing"]+a["exchanged"]+a["dividends"])
        for field in ("balance","realized","financing","fees","dividends","exchanged"):
            _safe(a[field])
        known = all(r["unrealized"] is not None for r in assets)
        accounts.append(dict(a, reserved=reserved(state,code), unsettled=_safe(pending),
            available=available(state,code), unrealized=_safe(sum(r["unrealized"] for r in assets)) if known else None))
    return accounts, rows
