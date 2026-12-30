"""Synthetic research rows. All screening inputs and prior outcomes are invented."""

from statistics import fmean, median

from .signals import calibrate, net_target
from .signals_screen import Bar, intraday, levels, momentum, require, stress, swing, vwap

ISSUERS = (
    ("Copperleaf Works", "Industry"),
    ("Juniper Transit", "Transport"),
    ("Orchid Looms", "Textiles"),
    ("Rainfield Grid", "Energy"),
    ("Silverbrook Care", "Healthcare"),
    ("Thistle Foods", "Consumer"),
    ("Northwind Mills", "Materials"),
    ("Claybird Tools", "Industry"),
    ("Riverbend Systems", "Technology"),
    ("Indigo Coast", "Transport"),
)


def _daily(i):
    result = []
    for j in range(253):
        close = 14000 + 4000 * i + 5 * (((12 - i) * j) // 5 + (7 * j) % 11)
        if j == 252:
            close += 180
        result.append(Bar(j, close - 20, close + 55, close - 70, close, 10000 + 200 * i + 10 * j))
    return result


def _minutes(i):
    start = 17000 + 4000 * i
    result = []
    for j, offset in enumerate((0, 20, 45, 25, 15, 30, 35, 20, 35, 40, 25, 40, 55, 45, 60, 220)):
        close = start + offset
        result.append(Bar(j, close - 10, close + 30, close - 25, close, 1000 if j < 15 or i == 6 else 2000))
    return result


def _training(i):
    # A frozen cell per fixture. Include losses and no-fills in the denominator.
    n = 48 if i == 4 else 100
    return {day: [2.25 - 0.05 * i, 1.8, -1, 0 if day % 3 == 0 else 1.7] for day in range(n)}


def rows(horizon):
    require(horizon in ("intraday", "swing"), "Unsupported horizon")
    daily = {name: _daily(i) for i, (name, _) in enumerate(ISSUERS)}
    ranks = momentum({name: [bar.close for bar in bars] for name, bars in daily.items()})
    results = []
    for i, (issuer, sector) in enumerate(ISSUERS):
        bars = daily[issuer] if horizon == "swing" else _minutes(i)
        price = bars[-1].close
        tick, fees, spread = 5, 45, 5
        sector_relative = (
            price / bars[-21].close - 1 - 0.006 if horizon == "swing" else price / bars[-4].close - 1 - 0.003
        )
        turn = median(b.volume * b.close for b in daily[issuer][-20:])
        blockers = []
        if i == 3:
            blockers.append("Results scheduled during the holding window")
        if i == 7:
            blockers.append("Independent exit quote unavailable")
        if horizon == "swing":
            limit, stop, atr = levels(bars, tick)
            stressed = stress(bars, stop, tick)
            if not swing(bars, "breakout", event_clear=True):
                blockers.append("No close above the prior 20-session high")
            if ranks.get(issuer, 0) < 0.8:
                blockers.append("Momentum outside the top fifth")
            metrics = dict(momentum=ranks.get(issuer), atr=float(atr), setup="20-session breakout")
            explanation = f"Momentum percentile {100 * ranks[issuer]:.0f}. The stop sits below the five-session low."
        else:
            limit = price
            stop = bars[-2].low - tick
            stressed = stop - tick
            if not intraday(bars, [1000] * 20, 0.003, 0.001):
                blockers.append("Opening break lacks volume or sector support")
            metrics = dict(
                relative_volume=bars[-1].volume / 1000, vwap=float(vwap(bars)), setup="Opening range continuation"
            )
            explanation = (
                f"Volume reached {metrics['relative_volume']:.1f} times the slot median. "
                "VWAP uses typical price and five-minute volume."
            )
        risk = limit - stressed + fees
        target = net_target(limit, stressed, fees, tick, 2)
        cell = _training(i)
        lower = calibrate(cell, 3, 4, 33 + i)
        if lower is None:
            blockers.append("Insufficient prior calibration")
        score = lower if horizon == "swing" else fmean(fmean(v) for v in cell.values())
        results.append(
            dict(
                issuer=issuer,
                sector=sector,
                price=price,
                stop=stop,
                target=target,
                limit=limit,
                fees=fees,
                reason=blockers[0] if blockers else "Eligible for synthetic replay",
                score=None if blockers else round(score, 5),
                explanation=explanation,
                history=[bar.close for bar in bars[-36:]],
                exclusions=blockers,
                spread=spread,
                affordable=limit + fees <= 100000,
                sector_relative=sector_relative,
                turnover=turn,
                stressed_loss=risk,
                source="Synthetic bars",
                calibration_sessions=len(cell),
                net_reward=target - limit - fees,
                lower_bound=lower,
                operational_paise=0,
                **metrics,
            )
        )

    def key(r):
        tie = (-r["sector_relative"], -r["turnover"]) if horizon == "swing" else (r["spread"],)
        return (r["score"] is None, -(r["score"] or 0), *tie, r["issuer"])

    return sorted(results, key=key)
