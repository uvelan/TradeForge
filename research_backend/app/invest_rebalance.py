"""Exact, read-only INR target comparison. No accounts or order submission.

The caller supplies a single dated cut and attests price eligibility per issuer.
Compare a no-action book with one simultaneous target proposal. A BLOCKED
comparison retains its hypothetical amounts, including an unfunded shortfall.
"""
import re

BPS = 10_000
MAX = 2**53 - 1
LIMITS = {"issuer_bps", "sector_bps", "invested_bps", "turnover_bps", "threshold_bps", "fee_bps"}
FIELDS = {"issuer", "sector", "quantity", "price", "target_bps", "eligible"}
ACTIONS = ("HOLD", "ADD", "REDUCE", "EXIT")


def _check(ok):
    if not ok:
        raise ValueError("Invalid paper allocation or amount outside the exact range")


def _amount(value, lower=0, upper=MAX):
    _check(type(value) is int and lower <= value <= upper)
    return value


def _validated(rows, cash, available, unsettled, policy):
    _amount(cash)
    _amount(available, 0, cash)
    _amount(unsettled)
    _check(type(policy) is dict and set(policy) == LIMITS | {"fixed_fee"})
    for key in LIMITS:
        _amount(policy[key], 0, BPS)
    _amount(policy["fixed_fee"])
    _check(type(rows) is list)
    issuers = set()
    for row in rows:
        _check(type(row) is dict and set(row) == FIELDS and type(row["eligible"]) is bool)
        issuer, sector = row["issuer"], row["sector"]
        _check(type(issuer) is str and re.fullmatch("[A-Z0-9][A-Z0-9_.-]{0,39}", issuer)
               and issuer not in issuers)
        issuers.add(issuer)
        _check(type(sector) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 &.,()/_+\-]{0,79}", sector))
        _amount(row["quantity"])
        _amount(row["price"], 1)
        _amount(row["target_bps"], 0, BPS)
    _check(sum(row["target_bps"] for row in rows) <= BPS)
    return sorted(rows, key=lambda row: row["issuer"])


def _weight(value, nav):
    # Round exposure up only for display. Undefined weights stay unknown.
    return _amount((value*BPS + nav-1)//nav) if nav > 0 else None


def _exposure(rows, cash, available, unsettled, policy, *, projected=False):
    positions = []
    sectors = {}
    for row in rows:
        quantity = row["projected_quantity"] if projected else row["quantity"]
        value = _amount(row["price"]*quantity)
        positions.append(value)
        sector = " ".join(row["sector"].split())
        # A spelling change in case or spacing must not bypass a sector cap.
        group = sectors.setdefault(sector.casefold(), dict(sector=sector, value=0))
        group["value"] += value
    invested = _amount(sum(positions))
    nav = _amount(cash + unsettled + invested, -MAX)
    breaches = []
    if available < 0:
        breaches.append("AVAILABLE_CASH")
    if nav < 0 or nav == 0 and invested:
        breaches.append("NONPOSITIVE_NAV")
    if nav > 0:
        if any(value*BPS > policy["issuer_bps"]*nav for value in positions):
            breaches.append("ISSUER_LIMIT")
        if any(group["value"]*BPS > policy["sector_bps"]*nav for group in sectors.values()):
            breaches.append("SECTOR_LIMIT")
        if invested*BPS > policy["invested_bps"]*nav:
            breaches.append("INVESTED_LIMIT")
    return dict(nav=nav, cash=_amount(cash, -MAX), available=_amount(available, -MAX),
                reserved=_amount(cash-available), unsettled=_amount(unsettled),
                invested=invested, invested_bps=_weight(invested, nav), breaches=breaches,
                sectors=[dict(group, bps=_weight(group["value"], nav)) for _,group in sorted(sectors.items())])


def _candidate(row, nav, policy):
    quantity, price = row["quantity"], row["price"]
    drift = row["target_bps"]*nav - quantity*price*BPS
    intended = "ADD" if drift > 0 else "EXIT" if not row["target_bps"] else "REDUCE"
    if not drift:
        intended = "HOLD"
    # Size against pre-cost NAV. Round toward no action so a positive target
    # never becomes a liquidation because one more share would cross it.
    units = abs(drift)//(price*BPS)
    value = units*price
    fee = _amount((value*policy["fee_bps"] + BPS-1)//BPS + policy["fixed_fee"]) if units else 0
    if not row["eligible"]:
        reason = "INELIGIBLE"
    elif not nav:
        reason = "NO_CAPITAL"
    elif not drift:
        reason = "ON_TARGET"
    elif abs(drift) < nav*policy["threshold_bps"]:
        reason = "BELOW_THRESHOLD"
    elif not units:
        reason = "WHOLE_SHARE_REQUIRED"
    elif drift < 0 and value <= fee:
        reason = "NONPOSITIVE_SALE"
    else:
        reason = "TARGET_WEIGHT"
    action = intended if reason == "TARGET_WEIGHT" else "HOLD"
    delta = units if action == "ADD" else 0 if action == "HOLD" else -units
    choices = []
    for option in ACTIONS:
        if option == "HOLD":
            why = reason if not delta else "NO_CHANGE"
        elif not row["eligible"]:
            why = "INELIGIBLE"
        elif option == intended:
            why = reason
        elif not quantity and option in ("REDUCE", "EXIT"):
            why = "NO_POSITION"
        elif option == "EXIT":
            why = "POSITIVE_TARGET"
        else:
            why = "OUTSIDE_TARGET"
        choices.append(dict(action=option, reason=why))
    return dict(row, action=action, reason=reason, delta=delta,
                projected_quantity=_amount(quantity+delta), notional=value if delta else 0,
                fee=fee if delta else 0, alternatives=choices)


def propose(rows, *, cash, available, unsettled, policy):
    """Calculate one deterministic, whole-share, paper-only comparison.

    Money is in paise. Cash includes reserves. Unsettled receipts contribute to
    NAV but never to spending power. The turnover limit applies to combined
    gross buy and sell notional divided by initial NAV. Fees reduce final NAV,
    including the denominator for unchanged holdings and sectors.
    """
    ordered = _validated(rows, cash, available, unsettled, policy)
    before = _exposure(ordered, cash, available, unsettled, policy)
    nav = before["nav"]
    candidates = [_candidate(row, nav, policy) for row in ordered]
    debit = _amount(sum(r["notional"]+r["fee"] for r in candidates if r["delta"] > 0))
    credit = _amount(sum(r["notional"]-r["fee"] for r in candidates if r["delta"] < 0))
    turnover = _amount(sum(r["notional"] for r in candidates))
    fees = _amount(sum(r["fee"] for r in candidates))
    after = _exposure(candidates, cash-debit, available-debit, unsettled+credit, policy, projected=True)
    _check(nav-fees == after["nav"] and before["reserved"] == after["reserved"])
    if turnover*BPS > policy["turnover_bps"]*nav:
        after["breaches"].append("TURNOVER_LIMIT")
    reasons = after["breaches"].copy()
    if any(r["reason"] == "NONPOSITIVE_SALE" for r in candidates):
        reasons.append("NONPOSITIVE_SALE")
    status = "BLOCKED" if reasons else "PROPOSED" if turnover else "NO_ACTION"
    for row in candidates:
        row["before_bps"] = _weight(row["price"]*row["quantity"], nav)
        row["after_bps"] = _weight(row["price"]*row["projected_quantity"], after["nav"])
    if status == "NO_ACTION":
        reasons = sorted({r["reason"] for r in candidates}) or ["EMPTY_PORTFOLIO"]
    return dict(status=status, order_authority=False, currency="INR", scale=100,
                fees=fees, turnover=turnover, turnover_bps=_weight(turnover, nav),
                reasons=reasons, before=before, after=after, rows=candidates)
