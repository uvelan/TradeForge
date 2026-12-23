"""Cash intraday diagnostics. All timestamps are UTC ms, all money is integer paise."""

from collections import Counter, defaultdict
from datetime import date
from itertools import pairwise
from statistics import mean
from typing import Literal

from pydantic import Field, model_validator

from .. import agent_charges
from . import intelligence, portfolio, research_inputs, validation
from .contracts import Input, check, digest, valid_symbol

VERSION = "cash-breakout-v1"
MINUTE = 60000
WINDOW = 30
HOLD = 15
FEATURES = ("move_bp", "range_bp", "volume_ratio", "break_bp")
METRICS = (
    "fcf_yield",
    "ev_ebitda",
    "peer_median",
    "peer_count",
    "roic",
    "net_debt",
    "margin_change_pp",
    "refinancing_gap",
    "delivery",
    "news",
    "fact_id",
    "published",
    "source",
)


class Study(Input):
    venue: Literal["NSE", "BSE"]
    provider: Literal["KITE_NSE", "KITE_BSE", "UPSTOX", "YAHOO", "PUBLIC_NSE_COMMUNITY"]
    start: str
    end: str
    symbols: list[str] = Field(min_length=1, max_length=50)
    capital_paise: int = Field(default=10_000_000, ge=10000, le=10**10)
    quantity: int = Field(default=1, ge=1, le=10000)
    slippage_bp: int = Field(default=3, ge=1, le=100)
    max_positions: int = Field(default=3, ge=1, le=12)
    tariffs: list[portfolio.Tariff] = Field(default_factory=list, max_length=50)
    trials: int = Field(default=1, ge=1, le=100000)
    short_eligible: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def validate_study(self):
        a, b = date.fromisoformat(self.start), date.fromisoformat(self.end)
        if (
            a.isoformat() != self.start
            or b.isoformat() != self.end
            or not 0 <= (b - a).days <= 366
            or len(set(self.symbols)) != len(self.symbols)
            or not all(valid_symbol(self.venue, x) for x in self.symbols)
            or not set(self.short_eligible) <= set(self.symbols)
            or self.provider.startswith("KITE")
            and self.provider != "KITE_" + self.venue
            or self.provider == "PUBLIC_NSE_COMMUNITY"
            and self.venue != "NSE"
        ):
            raise ValueError("Check dates, venue, unique symbols and short simulation scope")
        return self


def desk(venue, symbols, cutoff):
    """Separate received evidence from later imported financials and historical price labels."""
    rows = intelligence.enrich([{"symbol": s} for s in sorted(symbols)], venue, cutoff)
    events = intelligence.facts(venue, cutoff, limit=512)

    def headlines(symbol):
        return [
            {"id": f["id"], "title": f["title"], "published": f["published"], "source": f["source"]}
            for f in events
            if f["symbol"] == symbol
            and f["kind"] in ("NEWS", "MACRO", "EARNINGS", "EVENT")
            and not f.get("archival")
            and cutoff - f["known"] <= 86400000
        ][:5]

    output = {}
    for item in rows:
        symbol = item["symbol"]
        concerns = []
        if any(item.get(k) is None for k in ("fcf_yield", "ev_ebitda", "peer_median", "roic", "net_debt")):
            concerns.append("Incomplete fundamentals or peer sample")
        if (item.get("fcf_yield") or 0) < 0:
            concerns.append("Negative free cash flow")
        if (item.get("margin_change_pp") or 0) < 0:
            concerns.append("Margin compression")
        if (item.get("refinancing_gap") or 0) > 0:
            concerns.append("Refinancing gap")
        if (
            item.get("peer_median") is not None
            and item.get("ev_ebitda") is not None
            and item["ev_ebitda"] > item["peer_median"]
        ):
            concerns.append("Premium to sector peers")
        output[symbol] = {
            "fundamentals": {k: item.get(k) for k in METRICS},
            "news": headlines(symbol),
            "bear_case": concerns,
            "sector": item["sector"],
        }
    return {"cutoff": cutoff, "companies": output, "macro": headlines("*"), "order_authority": False}


def features(bars, stop):
    """Only completed candles. Output is invariant to both older and future bars."""
    sample = bars[stop - WINDOW : stop]
    check(
        len(sample) == WINDOW and all(y[0] - x[0] == MINUTE for x, y in pairwise(sample)),
        "Non-contiguous feature window",
        409,
    )
    prior = sample[:15]
    close = sample[-1][4]
    high, low = max(x[2] for x in prior), min(x[3] for x in prior)
    normal = sum(x[5] for x in sample[15:25])
    recent = sum(x[5] for x in sample[25:])
    side = "BUY" if close > high else "SELL" if close < low else None
    return {
        "at": sample[-1][0] + MINUTE,
        "side": side,
        "close": close,
        "move_bp": round(10000 * (close / sample[0][1] - 1), 4),
        "range_bp": round(10000 * (high - low) / low, 4),
        "volume_ratio": round(2 * recent / normal, 5) if normal else None,
        "break_bp": round(10000 * max(close - high, low - close, 0) / close, 4),
        "capacity": min(b[5] for b in sample[-5:]) // 100,
    }


def amount(price, bp):
    return (price * bp + 9999) // 10000


def price_trade(venue, side, qty, opening, closing, bp, tariff=None):
    sign = 1 if side == "BUY" else -1
    entry = opening + sign * amount(opening, bp)
    exit_price = closing - sign * amount(closing, bp)
    check(min(entry, exit_price) > 0, "Slippage exceeds price precision", 409)
    if tariff:
        first = portfolio.fees(venue, sign > 0, entry * qty, tariff)
        last = portfolio.fees(venue, sign < 0, exit_price * qty, tariff)
        costs = {k: first[k] + last[k] for k in first}
    else:
        costs = agent_charges.costs(venue, side, entry, exit_price, qty)
    gross = sign * (closing - opening) * qty
    slip = (amount(opening, bp) + amount(closing, bp)) * qty
    return {"gross": gross, "slippage": slip, "fees": costs, "net": gross - slip - sum(costs.values())}


def observations(session, study, identity):
    bars = session["bars"]
    for n in range(WINDOW, len(bars) - HOLD - 15, WINDOW):
        f = features(bars, n)
        check(
            f == features(bars[:n], n) == features(bars[n - WINDOW : n], WINDOW),
            "Lookahead or warm-up dependence",
            409,
        )
        reason = None
        if not f["side"]:
            reason = "Inside range"
        elif (f["volume_ratio"] or 0) < 1.2:
            reason = "Weak volume"
        elif f["capacity"] < study.quantity:
            reason = "Participation limit"
        elif f["side"] == "SELL" and session["symbol"] not in study.short_eligible:
            reason = "Short simulation disabled"
        elif study.provider in research_inputs.BROKERS and (
            not identity or not identity["indices"] or not identity["sector"]
        ):
            reason = "Missing dated universe"
        elif identity and any(day == session["day"] for day, _ in identity["actions"]):
            reason = "Corporate action"
        yield {
            "session": session["id"],
            "symbol": session["symbol"],
            "day": session["day"],
            "signal": f,
            "sector": (identity or {}).get("sector"),
            "reason": reason,
            "offset": n,
        }


def allocate(rows, study, realized):
    """All trades finish before the next cohort. Size and rank on completed evidence only."""
    reserved = 0
    sectors = set()
    slots = 0
    for row in sorted(rows, key=lambda r: (-r["signal"]["break_bp"], r["symbol"])):
        if row["reason"]:
            continue
        close = row["signal"]["close"]
        budget = study.quantity * (close + amount(close, study.slippage_bp))
        if realized <= -(study.capital_paise // 100):
            row["reason"] = "Daily loss limit"
        elif budget * 4 > study.capital_paise or reserved + budget > study.capital_paise + min(0, realized):
            row["reason"] = "Notional limit"
        elif slots >= study.max_positions or row["sector"] in sectors:
            row["reason"] = "Portfolio concentration"
        else:
            reserved += budget
            slots += 1
            sectors.add(row["sector"])


def settle(row, bars, study):
    # Execution at the next minute close, then a fixed 15-minute hold. No intra-bar path guesses.
    n = row.pop("offset")
    first, last = bars[n], bars[n + HOLD]
    side = row["signal"]["side"]
    if not side:
        return
    qty = study.quantity
    if first[5] < qty or last[5] < qty:
        row["reason"] = row["reason"] or "Unpriced"
        return
    args = (study.venue, side, qty, first[4], last[4])
    schedule = portfolio.tariff(study, study.venue, first[0])
    result = price_trade(*args, study.slippage_bp, schedule)
    result.update(
        stressed=price_trade(*args, 2 * study.slippage_bp, schedule)["net"],
        entry_ms=first[0] + MINUTE,
        exit_ms=last[0] + MINUTE,
        entry=first[4],
        exit=last[4],
        quantity=qty,
        side=side,
    )
    row["counterfactual" if row["reason"] else "trade"] = result


def stats(trades):
    equity = peak = drawdown = 0
    events = defaultdict(int)
    for t in trades:
        events[t["exit_ms"]] += t["net"]
    for _, value in sorted(events.items()):
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return {
        "count": len(trades),
        "wins": sum(t["net"] > 0 for t in trades),
        "net": equity if trades else None,
        "stressed": sum(t["stressed"] for t in trades) if trades else None,
        "drawdown": drawdown if trades else None,
        "expectancy": round(equity / len(trades), 2) if trades else None,
    }


def risk_review(rows, study):
    # Group simultaneous trades before measuring realized portfolio drawdown.
    cohorts = defaultdict(int)
    daily = defaultdict(dict)
    misses = []
    unpriced = False
    for row in rows:
        book = daily[row["day"]]
        symbol = row["symbol"]
        book.setdefault(symbol, 0)
        if trade := row.get("trade"):
            cohorts[trade["exit_ms"]] += trade["net"]
            book[symbol] += trade["net"]
        elif row["reason"] == "Unpriced":
            unpriced = True
        elif "counterfactual" in row:
            misses.append(row)
    values = [sum(d.values()) for d in daily.values()]
    blockers = ["Independent holdout and forward validation missing"]
    if not study.tariffs:
        blockers.append("Undated tariff estimate")
    if unpriced:
        blockers.append("Unpriced execution")
    if not cohorts or sum(values) <= 0:
        blockers.append("No positive net edge")
    if sum(r["trade"]["stressed"] for r in rows if "trade" in r) <= 0:
        blockers.append("Slippage stress failed")
    incomplete = sorted(day for day, book in daily.items() if len(book) < len(study.symbols))
    if incomplete:
        blockers.append("Incomplete daily universe")
    return {
        "blockers": blockers,
        "partial_days": incomplete,
        "sign_test": validation.significance(values, study.trials),
        "dependence": validation.dependence(list(daily.values())),
        "day_net": dict(zip(daily, values)),
        "unpriced": unpriced,
        "profitable_skips": sum(r["counterfactual"]["net"] > 0 for r in misses),
    }


def summarize(rows):
    trades = [r["trade"] for r in rows if "trade" in r]
    skips = Counter(r["reason"] for r in rows if r["reason"])
    review = defaultdict(list)
    for r in rows:
        if "counterfactual" in r:
            review[r["reason"]].append(r["counterfactual"])
    by_day = sorted({r["day"] for r in rows})
    boundary = by_day[len(by_day) // 2] if len(by_day) >= 2 else None
    drift = {}
    if boundary:
        for k in FEATURES:
            groups = [
                [
                    r["signal"][k]
                    for r in rows
                    if (r["day"] >= boundary) == recent and r["signal"][k] is not None
                ]
                for recent in (False, True)
            ]
            if all(groups):
                drift[k] = [round(mean(group), 4) for group in groups]
    return {
        "total": stats(trades),
        "sides": {s: stats([t for t in trades if t["side"] == s]) for s in ("BUY", "SELL")},
        "rejected": dict(skips),
        "missed": {k: stats(v) for k, v in review.items()},
        "drift": drift,
        "split": boundary,
        "days": len(by_day),
        "windows": len(rows),
    }


def evaluate(study, sessions, *, direction="MIXED"):
    check(direction in ("BUY", "SELL", "MIXED"), "Invalid direction")
    books = defaultdict(list)
    evidence = {}
    identities = {}
    for s in sessions:
        check(
            s["venue"] == study.venue
            and s["provider"] == study.provider
            and s["symbol"] in study.symbols
            and study.start <= s["day"] <= study.end
            and s["scale"] == 100
            and s["basis"] == "TRADE"
            and not s.get("quarantined")
            and research_inputs.complete(s),
            "Unsupported or partial history",
            409,
        )
        key = s["day"] + "/" + s["symbol"]
        check(key not in identities, "Duplicate session", 409)
        identity = research_inputs.issuer_at(s["venue"], s["symbol"], s["day"], s["start"], archival=True)
        if study.provider == "UPSTOX" and identity:
            check(s["source"] == study.venue + "_EQ|" + identity["isin"], "ISIN mismatch", 409)
        identities[key] = identity
        books[s["day"]].append(s)
    rows = []
    for day, group in sorted(books.items()):
        check(len({(s["start"], s["end"]) for s in group}) == 1, "Conflicting session clocks", 409)
        portfolio.tariff(study, study.venue, group[0]["start"])
        bars = {s["id"]: s["bars"] for s in group}
        cohorts = defaultdict(list)
        evidence[day] = desk(study.venue, [s["symbol"] for s in group], min(s["start"] for s in group))
        for s in group:
            for row in observations(s, study, identities[day + "/" + s["symbol"]]):
                if direction != "MIXED" and row["signal"]["side"] != direction:
                    continue
                cohorts[row["signal"]["at"]].append(row)
        realized = 0
        uncertain = False
        for _, cohort in sorted(cohorts.items()):
            if uncertain:
                for row in cohort:
                    row["reason"] = row["reason"] or "Prior execution unresolved"
            allocate(cohort, study, realized)
            for row in sorted(cohort, key=lambda r: r["symbol"]):
                settle(row, bars[row["session"]], study)
                uncertain |= row["reason"] == "Unpriced"
                realized += row.get("trade", {}).get("net", 0)
                rows.append(row)
    check(rows or (direction != "MIXED" and evidence), "No usable complete sessions in this selection", 404)
    return {
        "version": VERSION,
        "risk": risk_review(rows, study),
        "study": study.model_dump(),
        "sessions": sorted(s["id"] for s in sessions),
        "identities": identities,
        "desk": evidence,
        "rows": rows,
        "summary": summarize(rows),
        "feature_digest": digest([[r["session"], r["signal"]] for r in rows]),
        "promotion": "BLOCKED",
        "order_authority": False,
        "limitations": [
            "Archive clock for membership, received clock for financials",
            "Complete sessions only. Survivor and data availability bias possible",
            "Closing price proxy. Fees use supplied dated tariffs"
            if study.tariffs
            else "Closing price proxy and estimated fees. No executable quotes or dated tariff proof",
            "Independent holdout and prospective paper observations required",
        ],
    }
