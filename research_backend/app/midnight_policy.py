"""Cutoff-bound admission and paper-only plan math. All prices in five-decimal points."""
from statistics import median
from .midnight_calendar import Calendar


def calendar_gate(calendar, currencies, when, minutes):
    if isinstance(calendar, Calendar):
        return calendar.evidence(tuple(currencies), when, minutes)['status']
    if calendar is None:
        return "UNKNOWN_CALENDAR"
    left, right = when-minutes*60, when+minutes*60
    for currency in currencies:
        if not any(r["currency"] == currency and r["published"] <= when and
                   r["start"] <= left and r["end"] > right for r in calendar["coverage"]):
            return "UNKNOWN_CALENDAR"
    if any(e["currency"] in currencies and e["impact"] == "high" and
           e["published"] <= when and left <= e["at"] <= right for e in calendar["events"]):
        return "NEWS_BLACKOUT"
    return "PASS"


def impulse(bar, history, cfg):
    prev = history[-1]
    width = bar.h-bar.l
    body = abs(bar.c-bar.o)
    typical = median(abs(b.c-b.o) for b in history)
    overlap = max(0, min(bar.h,prev.h)-max(bar.l,prev.l))
    passes = bool(width and body >= typical*cfg["displacement_median_multiple"] and
                  body >= width*cfg["minimum_body_fraction"] and overlap <= width*cfg["maximum_overlap_fraction"])
    return dict(body=body, median_body=typical, width=width, overlap=overlap, passed=passes)


def position_size(risk, cfg):
    # Both pairs are USD-quoted, so one integer point costs USD 0.00001 per unit.
    budget = cfg["equity_usd"]*cfg["risk_fraction"]
    raw = budget/(risk/100000)
    units = int(raw//cfg["unit_increment"])*cfg["unit_increment"]
    return dict(equity=cfg["equity_usd"], risk_pct=cfg["risk_fraction"]*100,
                budget_usd=budget, conversion_to_usd=1, raw_units=raw, units=units,
                risk_usd=units*risk/100000)


def plan(side, edge, extreme, targets, cfg, spread):
    sign = 1 if side == "long" else -1
    stop = extreme-sign*cfg["stop_buffer_points"]
    risk = sign*(edge-stop)
    if risk <= 0:
        return {}, "INVALID_RISK"
    base = dict(entry=edge, stop=stop, risk=risk)
    if cfg["target"] == "fixed_2R":
        return base | dict(target=edge+sign*2*risk, planned_R=2), "PASS"
    valid = sorted((sign*(p-edge),name,p) for name,p in targets.items() if sign*(p-edge)>0)
    if not valid:
        return base,"NO_TARGET"
    gain, name, target = valid[0]
    result = base | dict(target=target, target_source=name, planned_R=gain/risk,
                         spread_risk=spread/risk, size=position_size(risk,cfg))
    for failed,reason in [(risk>cfg["maximum_risk_points"],"STOP_TOO_FAR"),
                          (gain/risk<cfg["minimum_R"],"INSUFFICIENT_REWARD"),
                          (spread/risk>cfg["spread_max_risk_fraction"],"SPREAD_RISK"),
                          (result["size"]["units"]<cfg["minimum_units"],"SIZE_BELOW_MINIMUM")]:
        if failed:
            return result,reason
    return result,"PASS"
