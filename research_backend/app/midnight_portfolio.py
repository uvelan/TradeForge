"""Phase 10 broker-isolated USD risk book for the Midnight paper rehearsal."""
from datetime import date
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

from .midnight_monitor import check

START_CENTS = 1_000_000
WEEKLY_CENTS = 10_000
DRAWDOWN_CENTS = 20_000


def cents(amount, rounding=ROUND_HALF_UP):
    return int((Decimal(str(amount)) * 100).to_integral_value(rounding=rounding))


def book(reports):
    """Reserve the first accepted USD slot until the next NY day, even on a non-fill."""
    check(set(reports) == {"AUDUSD", "GBPUSD"}, "Both pairs required")
    check(len({(r["scope"], r["broker"], r["last"], r["sessions"]) for r in reports.values()}) == 1,
          "Mismatched portfolio windows")
    rows = [dict(t, pair=pair) for pair, report in reports.items() for t in report["ledger"]]
    capital = peak = START_CENTS
    worst = losses = 0
    week = slot = halt = None
    seen = set()
    ledger = []
    for t in sorted(rows, key=lambda t: (t["day"], t["decision"], t["pair"], t["case"])):
        day = date.fromisoformat(t["day"])
        key = t["pair"], day, t["decision"]
        check(key not in seen, "Duplicate paper decision")
        seen.add(key)
        if week != day.isocalendar()[:2]:
            week, losses = day.isocalendar()[:2], 0
        risk = cents(t["risk_usd"], ROUND_CEILING)
        check(0 < risk <= START_CENTS // 200, "Invalid planned exposure")
        block = halt
        if not block:
            if slot == day:
                block = "USD slot reserved"
            elif risk > capital // 200:
                block = "Equity risk limit"
            elif losses + risk > WEEKLY_CENTS:
                block = "Weekly loss budget"
            elif peak - capital + risk > DRAWDOWN_CENTS:
                block = "Drawdown budget"
        item = dict(day=t["day"], pair=t["pair"], case=t["case"], decision=t["decision"],
                    risk_usd=risk / 100, blocked=block, pnl_usd=None)
        ledger.append(item)
        if block:
            continue
        slot = day
        if t["state"] == "unresolved":
            halt = "Unresolved exposure"
        elif t["state"] == "closed":
            # Use the simulated fill, including losses beyond the planned stop.
            pnl = cents(Decimal(str(t["risk_usd"])) * Decimal(str(t["net_r"])))
            capital += pnl
            losses += max(0, -pnl)
            peak = max(peak, capital)
            worst = max(worst, peak - capital)
            item["pnl_usd"] = pnl / 100
            if worst >= DRAWDOWN_CENTS:
                halt = "Maximum drawdown"
    return dict(start_usd=START_CENTS / 100, equity_usd=capital / 100, drawdown_usd=worst / 100,
                weekly_limit_usd=WEEKLY_CENTS / 100, drawdown_limit_usd=DRAWDOWN_CENTS / 100,
                accepted=sum(not t["blocked"] for t in ledger), blocked=sum(bool(t["blocked"]) for t in ledger),
                closed=sum(t["pnl_usd"] is not None for t in ledger), halt=halt, ledger=ledger)
