"""Unfunded Ownership model on a frozen 10,000 bp reference NAV."""

from dataclasses import dataclass
from datetime import UTC, datetime
from math import ceil, isfinite

from .ownership_facts import Firm, Report, rank


@dataclass(frozen=True)
class Member:
    issuer: str
    sector: str
    score: float | None
    held: int
    quality: float = 0
    turnover: float = 0
    pending: int = 0
    pending_sale: int = 0
    veto: bool = False
    cap: int = 500
    verified: bool = True


def _check(ok):
    if not ok:
        raise ValueError("Invalid normalized study input")


def _priority(row):
    return (-(row.score or 0), -row.quality, -row.turnover, row.issuer)


def _int(x):
    return type(x) is int and x >= 0


def share_budget(nav, weight_bp, price, fees, settled, *, occupied, lot=1):
    """Necessary affordability test only. Ledger admission and later ask still required."""
    _check(all(_int(x) for x in (nav, weight_bp, price, fees, settled, lot)))
    _check(nav > 0 and price > 0 and weight_bp <= 500 and lot > 0)
    return int(occupied is False and lot == 1 and price + fees <= min(settled, nav * weight_bp // 10000))


def rebalance(
    rows,
    cash_bp,
    gross_limit_bp,
    *,
    fee_bp=0,
    bought_bp=0,
    sold_bp=0,
    prior_fees_bp=0,
    version=0,
    expected_version=0,
    invested_limit=10000,
    sector_limit=2000,
    one_way_limit=1000,
    review=True,
):
    """Pure projection at one locked snapshot. Inputs count executed turnover only.

    Pending and proposed purchases reserve their maximum gross and costs once.
    No unverified sale creates headroom, cash or a preview slot. Caller supplies
    cash before pending reserves and after executed fees, with no unsettled credit.
    """
    _check(type(review) is bool and version == expected_version and _int(version) and _int(expected_version))
    _check(
        all(
            _int(v)
            for v in (cash_bp, fee_bp, bought_bp, sold_bp, prior_fees_bp, invested_limit, sector_limit, one_way_limit)
        )
    )
    _check(cash_bp <= 10000 and prior_fees_bp < 10000 and fee_bp < 10000)
    _check(gross_limit_bp is None or _int(gross_limit_bp))
    gross, one_way = min(gross_limit_bp or 0, 1000), min(1000, one_way_limit)
    sector_limit, invested_limit = min(2000, sector_limit), min(10000, invested_limit)
    members = {r.issuer: r for r in rows}
    _check(len(members) == len(rows))
    for r in rows:
        _check(type(r.verified) is bool and type(r.veto) is bool)
        _check(r.issuer and r.sector and all(_int(v) for v in (r.held, r.pending, r.pending_sale, r.cap)))
        _check(r.pending_sale <= r.held and r.held + r.pending <= 10000)
        _check(r.score is None or (isfinite(r.score) and 0 <= r.score <= 1))
        _check(0 <= r.quality <= 1 and isfinite(r.turnover) and r.turnover >= 0)

    def fee(amount):
        return ceil(amount * fee_bp / 10000)

    weights = {r.issuer: r.held + r.pending for r in rows}
    active = {k for k, v in weights.items() if v}
    desired = dict.fromkeys(weights, 0)
    valid = [
        r
        for r in rows
        if r.verified and not r.veto and r.score is not None and r.score >= (0.60 if r.held > 0 else 0.80)
    ]
    order = sorted(valid, key=lambda r: (r.held == 0, *_priority(r)))
    slots, remaining, sectors = set(active), invested_limit, {}
    for r in order:
        if len(slots) >= 24 and r.issuer not in slots:
            continue
        room = sectors.get(r.sector, sector_limit)
        amount = min(500, r.cap, remaining, room)
        desired[r.issuer] = amount
        if amount:
            slots.add(r.issuer)
            remaining -= amount
            sectors[r.sector] = room - amount

    def concentrated(projected, costs):
        nav = 10000 - costs
        if (
            nav <= 0
            or sum(x > 0 for x in projected.values()) > 24
            or sum(projected.values()) * 10000 > invested_limit * nav
        ):
            return True
        by_sector = {}
        for key, weight in projected.items():
            item = members[key]
            if weight * 10000 > min(500, item.cap) * nav:
                return True
            by_sector[item.sector] = by_sector.get(item.sector, 0) + weight
        return any(value * 10000 > sector_limit * nav for value in by_sector.values())

    buys = bought_bp + sum(r.pending for r in rows)
    sells = sold_bp + sum(r.pending_sale for r in rows)
    costs = prior_fees_bp + sum(fee(r.pending) + fee(r.pending_sale) for r in rows)
    cash = cash_bp - sum(r.pending for r in rows) - (costs - prior_fees_bp)
    incomplete = any(r.issuer in active and not r.veto and (r.score is None or not r.verified) for r in rows)
    discretionary = gross_limit_bp is not None and review and not incomplete
    excessive = concentrated(weights, costs) or cash < 0
    sales, additions = {}, {}
    exits = sorted(rows, key=lambda r: (not r.veto, r.score or 0, -r.quality, -r.turnover, r.issuer))
    for r in exits:
        if not r.veto and not discretionary:
            continue
        post_fee_cap = min(500, r.cap) * max(0, 10000 - costs) // 10000
        wanted = max(0, r.held - r.pending_sale - min(desired[r.issuer], post_fee_cap))
        size = wanted if r.veto else min(wanted, one_way - sells, gross - buys - sells)
        if size > 0:
            sales[r.issuer] = size
            sells += size
            costs += fee(size)
            cash -= fee(size)

    excessive |= cash < 0 or concentrated(weights, costs) or max(buys, sells) > one_way or buys + sells > gross
    if discretionary and not excessive:
        for r in order:
            k = r.issuer
            if r.pending_sale:
                continue
            gap = desired[k] - weights[k]
            for add in range(min(gap, one_way - buys, gross - buys - sells, cash), 0, -1):
                charge = fee(add)
                proposed = weights | {k: weights[k] + add}
                if add + charge > min(cash, gap) or concentrated(proposed, costs + charge):
                    continue
                weights = proposed
                additions[k] = add
                costs += charge
                buys += add
                cash -= add + charge
                break
    # Keep commitments in actual exposure until confirmed. Separately show
    # cancellations and trims needed at the final post-fee concentration limits.
    nav = max(0, 10000 - costs)
    room = invested_limit * nav // 10000
    by_sector = {}
    cancel, reduction_review = {}, {}
    retained = 0
    for r in sorted(rows, key=lambda item: (item.held == 0, item.veto, *_priority(item))):
        k = r.issuer
        sector_room = by_sector.get(r.sector, sector_limit * nav // 10000)
        ceiling = min(min(500, r.cap) * nav // 10000, sector_room, room) if retained < 24 else 0
        keep = min(weights[k], ceiling)
        if keep:
            retained += 1
        by_sector[r.sector] = sector_room - keep
        room -= keep
        if r.held > ceiling:
            reduction_review[k] = r.held - ceiling
        excess_pending = min(r.pending, max(0, r.held + r.pending - min(desired[k], ceiling)))
        if excess_pending:
            cancel[k] = excess_pending
    return dict(
        weights=weights,
        cancellations=cancel,
        reduction_review=reduction_review,
        desired=desired,
        additions=additions,
        sales=sales,
        breach=excessive,
        frozen=not discretionary or excessive,
        one_way_bp=max(buys, sells),
        gross_bp=buys + sells,
        fees_bp=costs,
        cash_bp=cash,
        version=version,
        enabled=False,
        unfilled={k: desired[k] - weights[k] for k in weights if desired[k] != weights[k]},
    )


def targets(rows, cash_bp, gross_limit_bp, **options):
    return rebalance(rows, cash_bp, gross_limit_bp, **options)["weights"]


def _ms(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


CUTOFF = _ms("2026-12-31T10:00:00")
DAY = 86400000


def _report(period, **data):
    at = _ms(period) + 40 * DAY
    return Report(period, at, at + DAY, data)


def examples():
    """Fictional consolidated statements. Values in INR millions and million shares."""
    engineering = (
        "Flint",
        "Tern",
        "Silverfern",
        "Cairn",
        "Lakewood",
        "Beacon",
        "Sorrel",
        "Plume",
        "Juniper",
        "Goldleaf",
        "Aster",
        "Kestrel",
    )
    banks = (
        "Brook",
        "Myrtle",
        "Hazel",
        "Tamarind",
        "Orchid",
        "Larch",
        "Harbour",
        "Sequoia",
        "Cypress",
        "Willow",
        "Birch",
        "Saffron",
    )
    result = []
    periods = (
        "2024-12-31",
        "2025-03-31",
        "2025-06-30",
        "2025-09-30",
        "2025-12-31",
        "2026-03-31",
        "2026-06-30",
        "2026-09-30",
    )
    for kind, names in (("operating", engineering), ("bank", banks)):
        for i, name in enumerate(names):
            bank = kind == "bank"
            annual = []
            for j in range(6):
                scale = 1.08**j
                op = (95 + 10 * i + (12 - i) * (-1) ** j) * scale
                pat = (op - 12) * 0.75
                annual.append(
                    _report(
                        f"{2021 + j}-03-31",
                        equity=(1300 if bank else 650) * scale,
                        assets=13700 * scale,
                        debt_including_leases=(280 - 12 * i) * scale,
                        cash=90 * scale,
                        operating_profit=op,
                        revenue=1150 * scale,
                        pretax=op - 12,
                        tax=0.25,
                        pat=(140 + 12 * i) * scale if bank else pat,
                        cfo=pat * (0.77 + 0.04 * i),
                        capex=54 * scale,
                        depreciation=32 * scale,
                        working_capital_change=7 * scale,
                        ebitda=op + 32 * scale,
                        preferred=0,
                        minority=8,
                        nonoperating=4,
                    )
                )
            quarters = tuple(
                _report(
                    d,
                    operating_profit=(95 + 10 * i) * (0.33 + j * 0.009),
                    pat=(47 + 4 * i) * (1 + j * 0.013),
                    assets=18300 + 350 * j,
                    equity=1750 + 35 * j,
                    capital=0.129 + 0.005 * i,
                    nnpa=0.025 - 0.0015 * i,
                    coverage=0.61 + 0.025 * i,
                    nim=0.033 + 0.0005 * i,
                    gnpa=0.05 - 0.002 * i,
                    casa=0.31 + 0.008 * i,
                    credit_cost=0.01,
                    loan_growth=0.11,
                )
                for j, d in enumerate(periods)
            )
            veto = i == 11
            snapshot = Report(
                "2026-12-31",
                CUTOFF - 2000,
                CUTOFF - 1000,
                dict(
                    shares=10,
                    price=(350 - 13 * i if bank else 245 + 4 * i),
                    turnover=[18000000 + 100000 * i + j * 5000 for j in range(20)],
                    governance="veto" if veto else "clear",
                    reviewer="Synthetic review desk",
                    reason="Unresolved audit qualification" if veto else "Auditor and related-party review completed",
                ),
            )
            result.append(
                Firm(
                    f"fixture-{kind}-{i:02}",
                    name + (" Bank" if bank else " Components"),
                    "Banking" if bank else "Engineering",
                    kind,
                    tuple(annual),
                    quarters,
                    snapshot,
                    "Deposit funding supports lending margins."
                    if bank
                    else "Repeat parts demand supports cash generation.",
                    "Revisit if net NPA exceeds 2%." if bank else "Revisit if cash conversion falls below 80%.",
                )
            )
    return result


def demo():
    rows = rank(examples(), CUTOFF)
    members = [
        Member(r["key"], r["sector"], r["score"], 0, r["quality"] or 0, r["turnover"], veto=r["veto"]) for r in rows
    ]
    weights = targets(members, 10000, 1000)
    for row in rows:
        row.update(
            weight_bp=weights[row["key"]],
            next_review="2027-03-31",
            annual_review="2027-12-31",
            funded=False,
            source="Synthetic consolidated statements",
            currency="INR",
        )
        if row["score"] is not None and row["score"] >= 0.8 and not row["weight_bp"]:
            row["reason"] = "Turnover budget exhausted"
    return rows
