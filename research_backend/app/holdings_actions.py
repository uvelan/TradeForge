"""Discrete, documented paper entitlements. Never infer a merger or delisting fill."""
from .holdings_engine import effect, key, positions, quantity, require, _safe
from .markets.contracts import digest


def _review(state, asset, e, code, *, freeze=True):
    if freeze:
        asset.update(status=code, mark=None, mark_day=None, adjusted_close=None)
    if not any(x["identity"]==asset["identity"] and x["code"]==code for x in state["exceptions"]):
        state["exceptions"].append(dict(identity=asset["identity"], symbol=asset["symbol"], day=e.day, code=code))


def _dividend(state, current, prior, day):
    cash = state["cash"]["INR"]
    payable = current["payment_date"]
    require(payable, "A dividend requires a payment date")
    total = _safe(current["quantity"]*current["cash_paise"])
    old = prior["amount"] if prior else 0
    if prior:
        if prior["payment_date"] <= day:
            # A paid correction is a delta today. Do not backdate a reversal.
            require(payable <= day, "Review the revised payment date of a paid dividend")
            cash["balance"] -= old
        else:
            state["unsettled"] = [x for x in state["unsettled"] if not (
                x["kind"]=="DIVIDEND" and x["ref"]==prior["ref"] and x["identity"]==prior["identity"])]
    if payable <= day:
        cash["balance"] += total
    elif total:
        state["unsettled"].append(dict(kind="DIVIDEND", currency="INR", identity=current["identity"], amount=total,
                                       due=payable, ref=current["ref"]))
    current["amount"] = total
    cash["dividends"] += total-old
    return total-old


def _change_units(state, asset, e, current, prior):
    # A correction cannot silently reprice a sale or re-run a later stop.
    ex = current["ex_date"]
    if (asset["status"] != "ACTIVE" or (asset["session"] and asset["session"]>=ex)
            or any(a["identity"]==asset["identity"] and a["action_id"]!=current["action_id"]
                   and (a["ex_date"]>ex or a["action"] in ("BONUS","SPLIT") and a["ex_date"]==ex)
                   for a in state["actions"].values())):
        return "RESTATEMENT_REQUIRED"
    numerator = current["new_units"]
    denominator = current["old_units"]
    if current["action"]=="BONUS":
        numerator += denominator
    final_new,final_old = numerator,denominator
    if prior:
        numerator *= prior["old_units"]
        denominator *= prior["new_units"] + (prior["old_units"] if prior["action"]=="BONUS" else 0)
    active = positions(state,asset)
    if any(lot["quantity"]*numerator % denominator for p in active for lot in p["lots"]):
        return "FRACTIONAL_UNITS"
    for p in active:
        for lot in p["lots"]:
            units = _safe(lot["quantity"]*numerator//denominator)
            lot.update(quantity=units, basis_units=units, basis_cost=lot["cost"])
        # Preserve raw acquisition prices and the total paid. A protective
        # level is rounded upward to a whole paise for a long-only position.
        if p["horizon"]=="SWING":
            original = prior["original_protection"] if prior else {k:p[k] for k in ("stop","trail")}
            current["original_protection"] = original
            for field,value in original.items():
                if value:
                    p[field] = _safe((value*final_old+final_new-1)//final_new)
    asset.update(mark=None, mark_day=None, adjusted_close=None)
    asset["quantities"][ex] = _safe(sum(quantity(p) for p in active))
    current["resulting_units"] = asset["quantities"][ex]


def _filing(state, asset, e, record):
    anchor = digest([record["issuer_id"],record["key"]])
    prior = state["filings"].get(anchor)
    require((prior["receipt"] if prior else None)==record["replaces"],
            "The previous filing receipt is missing or has changed")
    state["filings"][anchor] = record
    return effect(e,"FILING_REVISED" if prior else "FILING_AVAILABLE",asset=asset,
                  evidence=record["receipt"])


def apply_action(state, asset, e, evidence):
    if e.kind=="COMPANY":
        require(asset["isin"]==evidence["isin"], "The company has a different listing")
        if "filing" in evidence:
            return _filing(state,asset,e,evidence["filing"])
        terms = evidence["action"]
        ref = e.receipt
    else:
        terms = e.model_dump(exclude={"kind","key","day","venue","symbol"})
        ref = digest([asset["identity"],terms])
    anchor = digest([asset["identity"],terms["action_id"]])
    old = state["actions"].get(anchor)
    action, ex = terms["action"], terms["ex_date"]
    require((old["ref"] if old else None)==terms["replaces"],
            "Missing or stale action predecessor")
    require(not old or (old["action"]==action and old["ex_date"]==ex),
            "An action correction cannot change type or entitlement day")
    require(ex<=e.day, "The action has not taken effect")
    require(not any(k!=anchor and a["identity"]==asset["identity"] and a["ex_date"]==ex
                    and a["action"]==action for k,a in state["actions"].items()),
            "Correct the existing action instead of duplicating it")
    # The simulated entitlement is frozen at the last close before the ex date,
    # across both independent horizons, even if payment follows a disposal.
    prior_day = max((d for d in asset["quantities"] if d<ex),default=None)
    eligible = old["quantity"] if old else asset["quantities"].get(prior_day,0)
    current = dict(terms, identity=asset["identity"], symbol=asset["symbol"], ref=ref, quantity=eligible)
    if e.kind=="COMPANY":
        current.update({k:evidence[k] for k in ("issuer_id","listing_receipt","listing_ms","record_ms","known_ms")})
    reason, delta = action, None
    if action=="DIVIDEND":
        delta = _dividend(state,current,old,e.day)
        reason = "DIVIDEND_CORRECTED" if old else "DIVIDEND_EARNED"
    elif action=="RIGHTS":
        rights, rem = divmod(eligible*current["new_units"],current["old_units"])
        current.update(entitled=_safe(rights), remainder=rem)
        if eligible:
            _review(state,asset,e,"RIGHTS_REVIEW",freeze=False)
        reason = "RIGHTS_REVIEW"
    else:
        for horizon in ("INVEST","SWING"):
            state["orders"].pop(key(asset,horizon),None)
        issue = None
        if action in ("SPLIT","BONUS"):
            issue = _change_units(state,asset,e,current,old)
        elif action=="SYMBOL_CHANGE":
            require(not old and asset["status"]=="ACTIVE" and not any(
                a["venue"]==asset["venue"] and a["symbol"]==current["new_symbol"]
                for a in state["assets"].values()), "Symbol is already in use or needs reconciliation")
            asset["symbol"] = current["new_symbol"]
        else:
            require(action=="DELISTED" or current["target_isin"]!=asset["isin"],
                    "A merger must identify another listing")
            issue = "DELISTED" if action=="DELISTED" else "MERGER_REVIEW"
        if issue:
            reason = issue
            _review(state,asset,e,issue)
    state["actions"][anchor] = current
    return effect(e,reason,asset=asset,quantity=eligible,amount=delta,evidence=ref)
