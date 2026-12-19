"""Offline measurements from one issuer's dated annual heads and one INR return series."""

from calendar import monthrange
from datetime import UTC, date, datetime, time, timedelta, timezone
from fractions import Fraction
import re


_IST = timezone(timedelta(hours=5, minutes=30))
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_SCOPE = ("CONSOLIDATED", "STANDALONE")
_FIELDS = ("revenue", "net_income", "operating_cash_flow", "capex", "debt", "cash", "equity", "ebitda")


def _require(condition):
    if not condition:
        raise ValueError("Invalid investment measurement inputs")


def _amount(n):
    _require(type(n) is int and abs(n) < 2**53)
    return n


def _day(value):
    _require(type(value) is str and re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", value))
    return date.fromisoformat(value)


def _scaled(numerator, denominator, scale=10_000):
    """Round once at the output boundary, nearest integer with ties away from zero."""
    if numerator is None or denominator is None or denominator <= 0:
        return None
    n, remainder = divmod(abs(numerator)*scale, denominator)
    rounded = n + (2*remainder >= denominator)
    return _amount(-rounded if numerator < 0 else rounded)


def _difference(left, right):
    if left is None or right is None:
        return None
    return _amount(left-right)


def _growth(current, prior):
    if current is None or prior is None:
        return None
    return _scaled(current-prior, prior)


def _comparable(current, prior):
    if current.year != prior.year+1 or current.month != prior.month:
        return False
    return current.day == prior.day or all(d.day == monthrange(d.year, d.month)[1] for d in (current, prior))


def _periods(filings, day, scope):
    """Respect both reporting and local availability dates. Never resurrect an older amendment."""
    _require(type(filings) is list and len(filings) <= 512 and scope in _SCOPE)
    end = datetime.combine(day+timedelta(days=1), time(), _IST)
    end_ms = (end-_EPOCH)//timedelta(milliseconds=1)
    eligible = {}
    for row in filings:
        _require(type(row) is dict and row.get("kind") == "FILING"
                 and row.get("frequency") in ("ANNUAL", "QUARTERLY") and row.get("scope") in _SCOPE)
        if row["scope"] != scope or row["frequency"] != "ANNUAL":
            continue
        period = _day(row.get("period"))
        received = _amount(row.get("received_ms"))
        if period > day or received >= end_ms:
            continue
        _require(type(row.get("published")) is str)
        published = datetime.fromisoformat(row["published"])
        _require(published.tzinfo is not None)
        if published >= end:
            continue
        _require(period <= published.astimezone(_IST).date()
                 and published-_EPOCH <= timedelta(milliseconds=received)
                 and row.get("currency") == "INR" and row.get("unit") == "PAISE"
                 and type(row.get("id")) is str and re.fullmatch("[0-9a-f]{64}", row["id"])
                 and period not in eligible)
        data = row.get("values")
        _require(type(data) is dict and data.keys() <= set(_FIELDS))
        for value in data.values():
            if value is not None:
                _amount(value)
        eligible[period] = row
    dates = sorted(eligible, reverse=True)
    if not dates:
        return {}, {}, ["NO_ANNUAL_FILING"]
    current = eligible[dates[0]]
    if len(dates) < 2 or not _comparable(dates[0], dates[1]):
        return current, {}, ["NO_COMPARABLE_YEAR"]
    return current, eligible[dates[1]], []


def metrics(filings, *, day, scope, market_cap):
    """Amounts in paise, ratios in basis points, positive earnings/book multiples in hundredths.

    The caller supplies one issuer's active heads at the knowledge cutoff. Current facts never
    fall back to older reports. Only the immediately preceding annual period can supply a base.
    """
    if market_cap is not None:
        _require(_amount(market_cap) > 0)
    current, previous, issues = _periods(filings, _day(day), scope)
    prior = previous.get("values", {})
    values = {field: current.get("values", {}).get(field) for field in _FIELDS}
    for key in ("capex", "debt", "cash"):
        if values[key] is not None and values[key] < 0:
            issues.append("NEGATIVE_"+key.upper())
            values[key] = None

    revenue, earnings, equity = values["revenue"], values["net_income"], values["equity"]
    old_revenue, old_earnings, old_equity = (prior.get(k) for k in ("revenue", "net_income", "equity"))
    for label, denominator in (("REVENUE", revenue), ("EARNINGS", earnings), ("EQUITY", equity),
                               ("PRIOR_REVENUE", old_revenue), ("PRIOR_EARNINGS", old_earnings),
                               ("PRIOR_EQUITY", old_equity)):
        if denominator is not None and denominator <= 0:
            issues.append("NONPOSITIVE_"+label)

    free_cash = _difference(values["operating_cash_flow"], values["capex"])
    # Use both positive equity endpoints. Do not round their average to paise.
    roe = None
    if earnings is not None and equity is not None and old_equity is not None and min(equity, old_equity) > 0:
        roe = _scaled(2*earnings, equity+old_equity)
    values.update(market_cap=market_cap, free_cash_flow=free_cash, net_debt=_difference(values["debt"], values["cash"]),
                  revenue_growth_bps=_growth(revenue, old_revenue),
                  earnings_growth_bps=_growth(earnings, old_earnings),
                  net_margin_bps=_scaled(earnings, revenue),
                  ebitda_margin_bps=_scaled(values["ebitda"], revenue),
                  debt_to_equity_bps=_scaled(values["debt"], equity), roe_bps=roe,
                  fcf_yield_bps=_scaled(free_cash, market_cap),
                  pe_x100=_scaled(market_cap, earnings, 100), pb_x100=_scaled(market_cap, equity, 100))
    return dict(period=current.get("period"), prior_period=previous.get("period"),
                filing_id=current.get("id"), prior_filing_id=previous.get("id"), scope=scope,
                unknown=sorted(k for k, value in values.items() if value is None), issues=issues, **values)


def _bps(ratio):
    return _scaled(ratio.numerator, ratio.denominator)


def performance(points):
    """Link exact total returns, undoing only net external flows at each period end.

    The initial NAV is the funded starting value. Distributions retained in NAV and
    trading costs stay in returns. Drawdowns are positive peak-to-trough magnitudes
    at the supplied dates. The benchmark is a synchronized INR total-return series.
    """
    _require(type(points) is list and 2 <= len(points) <= 2048)
    wealth = relative = benchmark_trough = Fraction(1)
    peak = deposits = withdrawals = drawdown = 0
    previous_day = previous_nav = None
    for point in points:
        _require(type(point) is dict and point.keys() == {"day", "nav", "flow", "benchmark"})
        day = _day(point["day"])
        nav, flow, benchmark = (_amount(point[k]) for k in ("nav", "flow", "benchmark"))
        _require(nav > 0 and benchmark > 0 and _amount(nav-flow) > 0)
        if previous_day is None:
            _require(flow == 0)
        else:
            _require(previous_day < day)
            growth = Fraction(nav-flow, previous_nav)
            wealth *= growth
            # Reset at each new high. A withdrawal alone must never cause a drawdown.
            relative = min(1, relative*growth)
            # Rounding is monotone, so the maximum of displayed drawdowns equals
            # the displayed exact maximum. Avoid cross-multiplying two unbounded
            # fractions at every step. Growth and peak tracking remain exact.
            drawdown = max(drawdown, _scaled(relative.denominator-relative.numerator, relative.denominator))
            deposits += max(flow, 0)
            withdrawals += max(-flow, 0)
        peak = max(peak, benchmark)
        benchmark_trough = min(benchmark_trough, Fraction(benchmark, peak))
        previous_day, previous_nav = day, nav

    first, last = points[0], points[-1]
    net = deposits-withdrawals
    reference = Fraction(last["benchmark"], first["benchmark"])
    return dict(start_day=first["day"], end_day=last["day"], observations=len(points),
                opening_nav=first["nav"], closing_nav=last["nav"], net_flow=_amount(net),
                deposits=_amount(deposits), withdrawals=_amount(withdrawals),
                gain=_amount(last["nav"]-first["nav"]-net), return_bps=_bps(wealth-1),
                benchmark_return_bps=_bps(reference-1), excess_bps=_bps(wealth-reference),
                max_drawdown_bps=drawdown, benchmark_drawdown_bps=_bps(1-benchmark_trough))
