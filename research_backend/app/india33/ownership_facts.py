"""Synthetic as-of reports, independent valuation scenarios and full-universe peer ranks."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import UTC, date, datetime
from math import isfinite
from statistics import fmean, median, pstdev


@dataclass(frozen=True)
class Report:
    period: str
    published: int
    received: int
    data: dict
    revision: int = 1
    scope: str = "consolidated"
    units: str = "INR millions, million shares, decimal ratios"
    disputed: bool = False
    comparable: bool = True


@dataclass(frozen=True)
class Firm:
    key: str
    issuer: str
    sector: str
    kind: str
    annual: tuple[Report, ...]
    quarterly: tuple[Report, ...]
    snapshot: Report
    thesis: str
    counterevidence: str


def _check(condition, reason):
    if not condition:
        raise ValueError(reason)


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _asof(reports, cutoff, count, step):
    valid = {}
    revisions = {}
    for r in reports:
        if not all(type(t) is int and 0 < t < cutoff for t in (r.published, r.received)):
            continue  # No common order is asserted for these fixture sources.
        key = date.fromisoformat(r.period)
        _check(key <= datetime.fromtimestamp(r.published / 1000, UTC).date(), "Future statement period")
        _check(type(r.revision) is int and r.revision >= 0, "Invalid revision")
        _check(type(r.disputed) is bool and type(r.comparable) is bool and isinstance(r.data, dict), "Invalid filing")
        prior = revisions.setdefault((key, r.revision), r)
        # Python considers False and 0 equal, but only one is a financial amount.
        _check(prior == r and all(type(prior.data[k]) is type(v) for k, v in r.data.items()), "Conflicting revisions")
        if key not in valid or valid[key].revision < r.revision:
            valid[key] = r
    dates = sorted(valid)[-count:]
    _check(len(dates) == count, "Incomplete point-in-time history")
    rows = [valid[d] for d in dates]
    for i, r in enumerate(rows):
        _check(
            r.disputed is False and r.comparable is True and r.scope == "consolidated" and r.units == Report.units,
            "Disputed units, scope or comparability",
        )
        if i:
            a, b = dates[i - 1], dates[i]
            _check((b.year - a.year) * 12 + b.month - a.month == step, "Nonconsecutive reports")
    return rows


def _read(row, fields):
    values = [row.data.get(k) for k in fields.split()]
    _check(all(_number(v) for v in values), "Missing critical field")
    return values


def dcf(fcff, net_claims, shares, rate, perpetual, incremental_roic, growth):
    """Five explicit annual INR FCFF flows followed by reinvestment-funded growth."""
    _check(
        all(_number(x) for x in (fcff, net_claims, shares, rate, perpetual, incremental_roic, growth))
        and shares > 0
        and fcff > 0
        and 0 <= perpetual < rate
        and incremental_roic > max(perpetual, growth)
        and growth > -1,
        "Unsupported terminal assumptions",
    )
    flows = [fcff * (1 + growth) ** y for y in range(1, 6)]
    nopat = flows[-1] / (1 - growth / incremental_roic)
    terminal = nopat * (1 + perpetual) * (1 - perpetual / incremental_roic) / (rate - perpetual)
    enterprise = sum(x / (1 + rate) ** i for i, x in enumerate(flows, 1)) + terminal / (1 + rate) ** 5
    return (enterprise - net_claims) / shares


def _valuation(fcff, claims, shares, price):
    def model(rate, growth, terminal=0.035):
        return dcf(fcff, claims, shares, rate, terminal, 0.18, growth)

    low, high = -0.4, 0.17
    implied = None
    if model(0.115, low) <= price <= model(0.115, high):
        for _ in range(60):
            mid = (low + high) / 2
            if model(0.115, mid) < price:
                low = mid
            else:
                high = mid
        implied = (low + high) / 2
    return {
        "bear": model(0.135, 0.01),
        "base": model(0.115, 0.065),
        "bull": model(0.10, 0.10),
        "method": "5-year FCFF, INR per share",
        "implied_growth": implied,
        "assumptions": {
            "growth": [0.01, 0.065, 0.10],
            "discount": [0.135, 0.115, 0.10],
            "terminal": 0.035,
            "incremental_roic": 0.18,
            "net_claims": claims,
        },
        "sensitivity": [
            {"discount": r, "terminal": g, "value": model(r, 0.065, g)}
            for r in (0.10, 0.115, 0.135)
            for g in (0.025, 0.035, 0.045)
        ],
    }


def _operating(annual, quarters, shares, price):
    invested, roics, profits, operating_cash, history = [], [], [], [], []
    for i, r in enumerate(annual):
        equity, debt, cash = _read(r, "equity debt_including_leases cash")
        invested.append(equity + debt - cash)
        _check(invested[-1] > 0, "Nonpositive invested capital")
        if not i:
            continue
        sales, op, pretax, tax, pat, cfo, capex, da, wc = _read(
            r, "revenue operating_profit pretax tax pat cfo capex depreciation working_capital_change"
        )
        _check(pretax > 0 and 0 <= tax <= 1 and capex >= 0, "Invalid tax or profit basis")
        nopat = op * (1 - tax)
        roics.append(nopat / fmean(invested[-2:]))
        profits.append(pat)
        operating_cash.append(cfo)
        history.append(
            dict(
                period=r.period,
                revenue=sales,
                roic=roics[-1],
                pat=pat,
                cfo=cfo,
                fcf=cfo - capex,
                margin=op / sales if sales > 0 else None,
                conversion=cfo / pat if pat > 0 else None,
                revision=r.revision,
            )
        )
    ebitda, preferred, minority, nonoperating = _read(annual[-1], "ebitda preferred minority nonoperating")
    trailing = sum(_read(r, "operating_profit")[0] for r in quarters[-4:])
    claims = debt + preferred + minority - cash
    ev = shares * price + claims
    _check(min(trailing, ev, sum(profits), ebitda) > 0, "Invalid EV, earnings or EBITDA")
    a, b = history[0]["revenue"], history[-1]["revenue"]
    fcff = nopat + da - capex - wc
    metrics = dict(
        roic=median(roics),
        deviation=pstdev(roics),
        conversion=sum(operating_cash) / sum(profits),
        leverage=(debt - cash) / ebitda,
        multiple=ev / trailing,
        fcff=fcff,
        cagr=(b / a) ** 0.25 - 1 if min(a, b) > 0 else None,
    )
    vector = (metrics["roic"], -metrics["deviation"], metrics["conversion"], -metrics["leverage"], -metrics["multiple"])
    val = _valuation(fcff, claims - nonoperating, shares, price) if fcff > 0 else {"reason": "Nonpositive FCFF"}
    return history, metrics, vector, val


def _bank(annual, quarters, shares, price):
    history = []
    for row in annual:
        pat, assets, equity = _read(row, "pat assets equity")
        _check(min(assets, equity) > 0, "Invalid bank balance sheet")
        history.append(dict(period=row.period, pat=pat, assets=assets, equity=equity, revision=row.revision))
    pat = sum(_read(row, "pat")[0] for row in quarters[-4:])
    assets, equity, capital, nnpa, coverage, nim, gnpa, casa, cost, loans = _read(
        quarters[-1], "assets equity capital nnpa coverage nim gnpa casa credit_cost loan_growth"
    )
    a0, e0 = _read(quarters[-5], "assets equity")
    _check(
        min(a0, assets, e0, equity) > 0
        and all(0 <= x <= 1 for x in (capital, nnpa, coverage, gnpa, casa))
        and nnpa <= gnpa,
        "Invalid bank evidence",
    )
    roa, roe, book = pat / fmean([a0, assets]), pat / fmean([e0, equity]), equity / shares
    metrics = dict(
        roa=roa,
        roe=roe,
        capital=capital,
        nnpa=nnpa,
        coverage=coverage,
        multiple=price / book,
        nim=nim,
        gnpa=gnpa,
        casa=casa,
        credit_cost=cost,
        loan_growth=loans,
    )
    # Constant sustainable ROE model. No industrial debt multiple or FCFF.
    rates = (0.15, 0.13, 0.11)
    valuation = (
        {
            label: book * (roe - 0.04) / (rate - 0.04)
            for label, rate in zip(("bear", "base", "bull"), rates, strict=True)
        }
        if roe > 0.04
        else {"reason": "Unsupported payout"}
    )
    valuation.update(
        method="Sustainable ROE and book value", assumptions=dict(roe=roe, growth=0.04, cost_of_equity=rates)
    )
    return history, metrics, (roa, capital, -nnpa, coverage, -price / book), valuation


def _dossier(firm, cutoff):
    row = dict(
        key=firm.key,
        issuer=firm.issuer,
        sector=firm.sector,
        kind=firm.kind,
        score=None,
        rank=None,
        quality=None,
        value=None,
        turnover=0,
        history=[],
        metrics={},
        valuation={},
        veto=False,
        explanation=firm.thesis,
        counterevidence=firm.counterevidence,
        cutoff=cutoff,
    )
    try:
        snap = _asof((firm.snapshot,), cutoff, 1, 0)[0]
        current = datetime.fromtimestamp(cutoff / 1000, UTC).date()
        _check(firm.sector and date.fromisoformat(snap.period) == current, "Stale price or missing sector")
        status, reviewer, reason = (snap.data.get(k) for k in ("governance", "reviewer", "reason"))
        row.update(governance=status, reviewer=reviewer, governance_reason=reason, veto=status == "veto")
        _check(status == "clear" and reviewer and reason, "Governance veto or missing review")
        price, shares = _read(snap, "price shares")
        turnover = snap.data.get("turnover", ())
        _check(
            min(price, shares) > 0 and len(turnover) == 20 and all(_number(x) and x >= 0 for x in turnover),
            "Missing shares, price or turnover",
        )
        row.update(price=price, turnover=median(turnover))
        _check(firm.kind in ("operating", "bank"), "Specialist template unavailable")
        annual = _asof(firm.annual, cutoff, 6 if firm.kind == "operating" else 5, 12)
        quarters = _asof(firm.quarterly, cutoff, 8, 3)
        end = date.fromisoformat(annual[-1].period)
        year, m = divmod(end.year * 12 + end.month - 1 + 18, 12)
        _check(
            current <= date(year, m + 1, min(end.day, monthrange(year, m + 1)[1])), "Annual evidence over 18 months old"
        )
        _check((current - date.fromisoformat(quarters[-1].period)).days <= 150, "Quarter over 150 days old")
        compute = _bank if firm.kind == "bank" else _operating
        history, metrics, vector, val = compute(annual, quarters, shares, price)
        row.update(
            history=history,
            metrics=metrics,
            valuation=val,
            vector=vector,
            reason="Peer group below ten",
            latest_quarter=quarters[-1].period,
            source_received_ms=snap.received,
        )
    except ValueError as exc:
        row["reason"] = str(exc)
    return row


def rank(firms, cutoff):
    rows = [_dossier(f, cutoff) for f in firms]
    _check(len({r["key"] for r in rows}) == len(rows) and all(r["key"] for r in rows), "Duplicate issuer")
    groups = {}
    for row in rows:
        if "vector" in row:
            groups.setdefault((row["sector"], row["kind"]), []).append(row)
    for peers in groups.values():
        n = len(peers)
        for row in peers:
            row["peers"] = n
            if n < 10:
                continue
            percentiles = []
            for j, x in enumerate(row["vector"]):
                values = [other["vector"][j] for other in peers]
                percentiles.append((sum(v < x for v in values) + (values.count(x) - 1) / 2) / (n - 1))
            quality, value = fmean(percentiles[:4]), percentiles[-1]
            score = (quality + value) / 2
            row.update(
                quality=quality,
                value=value,
                score=score,
                percentiles=percentiles,
                reason="Eligible" if score >= 0.8 else "Below 0.80 entry score",
            )

    def order(r):
        return (r["score"] is None, -(r["score"] or 0), -(r["quality"] or 0), -r["turnover"], r["key"])

    for peers in groups.values():
        for i, row in enumerate(sorted(peers, key=order), 1):
            if row["score"] is not None:
                row["rank"] = i
    return sorted(rows, key=order)
