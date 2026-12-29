"""Read-only projections of isolated paper desks and independent one-share diagnostics."""

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Literal, Protocol

type Venue = Literal["FX", "NSE", "BSE"]
INDIA = ("NSE", "BSE")


@dataclass(frozen=True)
class Decision:
    meaning: str
    order_authority: Literal[False] = field(default=False, init=False)


def interpret(venue: Venue, label: str | None, now_ms: int, expiry_ms: int | None) -> Decision:
    """Translate an FX review or an India diagnostic score, never a desk order."""
    if venue in INDIA and label == "PASS":
        return Decision("BELOW_THRESHOLD")
    if venue == "FX" and label == "SKIP":
        return Decision("REVIEW_VETO")
    if (venue, label) not in (("FX", "PASS"), ("NSE", "PENDING"), ("BSE", "PENDING")):
        return Decision("UNKNOWN")
    if type(expiry_ms) is not int or type(now_ms) is not int or min(expiry_ms, now_ms) < 0:
        return Decision("UNKNOWN")
    if now_ms >= expiry_ms:
        return Decision("EXPIRED")
    return Decision("FURTHER_CHECKS" if venue == "FX" else "WAIT_QUOTE")


@dataclass(frozen=True)
class Session:
    """An operator-verified source binding with no credential or raw provider payload."""

    venue: Venue
    source: str
    generation: int
    symbol: str
    mapping: str
    issuer: str | None
    calendar: str
    open_ms: int
    close_ms: int
    authenticated: bool
    expires_ms: int | None

    def status(self, now_ms: int, *, warn_ms: int) -> str:
        if (
            type(now_ms) is not int
            or type(warn_ms) is not int
            or min(now_ms, warn_ms) < 0
            or not all(
                isinstance(x, str) and x.strip() for x in (self.calendar, self.symbol, self.mapping, self.source)
            )
            or self.venue not in ("FX", *INDIA)
            or type(self.generation) is not int
            or self.generation < 0
            or (self.venue in INDIA and (not isinstance(self.issuer, str) or not self.issuer.strip()))
            or type(self.open_ms) is not int
            or type(self.close_ms) is not int
            or not 0 <= self.open_ms < self.close_ms
        ):
            return "UNKNOWN"
        if self.authenticated is not True or type(self.expires_ms) is not int or now_ms >= self.expires_ms:
            return "RENEW_REQUIRED"
        if not self.open_ms <= now_ms < self.close_ms:
            return "CLOSED"
        return "RENEW_SOON" if self.expires_ms - now_ms <= warn_ms else "ACTIVE"


@dataclass(frozen=True)
class Mark:
    binding: Session
    observed_ms: int
    received_ms: int
    bid: int
    ask: int
    trade_ms: int | None = None


def price(
    session: Session, mark: Mark | None, now_ms: int, side: Literal["BUY", "SELL"], *, due_ms: int | None = None
) -> int | None:
    """Executable side of a pinned, fresh observation. A mark alone cannot prove a settlement."""
    if (
        mark is None
        or mark.binding != session
        or session.status(now_ms, warn_ms=0) != "ACTIVE"
        or side not in ("BUY", "SELL")
        or any(type(x) is not int for x in (mark.bid, mark.ask, mark.observed_ms, mark.received_ms))
        or not 0 < mark.bid <= mark.ask
        or not session.open_ms <= mark.observed_ms <= mark.received_ms <= now_ms
    ):
        return None
    oldest = mark.observed_ms
    if session.venue in INDIA:
        if type(mark.trade_ms) is not int or not session.open_ms <= mark.trade_ms <= mark.observed_ms:
            return None
        oldest = mark.trade_ms
    if now_ms - oldest > 10_000 or (due_ms is not None and (type(due_ms) is not int or oldest < due_ms)):
        return None
    return mark.ask if side == "BUY" else mark.bid


@dataclass(frozen=True)
class Desk:
    pool: str
    currency: str
    cash: int
    reserved: int | None
    pending: int
    positions: int
    unpriced: int
    unsettled: int


def desk(state: dict, *, family: str | None = None) -> Desk:
    """Read one paper_ledger state. Keep both India venues within their one supervised INR account."""
    account = state["account"]
    pool, unit = account["portfolio"], account["currency"]
    expected: str | None
    if family is not None:
        arms = {"Original": "ABCDEF", "V3": "ABCDEFGHIJKL"}.get(family, "")
        if pool not in {f"fx_comparison_{arm}" for arm in arms}:
            raise ValueError("invalid comparison origin")
        pool = f"{family}/{pool}"
        expected = "USD"
    else:
        expected = {"desk_fx_v1": "USD", "desk_india_v1": "INR"}.get(pool)
    if state["mode"] != "PAPER" or not expected or expected != unit or type(state["cash"]) is not int:
        raise ValueError("invalid native account")
    for position in (*state["positions"].values(), *state["pending"].values()):
        item = position["item"]
        if item["currency"] != unit or item["venue"] not in (INDIA if unit == "INR" else ("FX",)):
            raise ValueError("cross-pool inventory")
    return Desk(
        pool,
        unit,
        state["cash"],
        state["capital_held"],
        len(state["pending"]),
        len(state["positions"]),
        sum(p["unpriced"] for p in state["positions"].values()),
        len(state["unsettled"]),
    )


class IndiaLedger(Protocol):
    """Read-only subset of scripts.india_book. No scanner, writer or provider is required."""

    LISTINGS: Mapping[str, str]

    def validate(self, book: dict) -> None: ...
    def reserved(self, book: dict) -> int: ...


@dataclass(frozen=True)
class Sale:
    symbol: str
    issuer: str
    opened_ms: int
    buy: int
    due_ms: int
    closed_ms: int | None
    sell: int | None
    fees: int | None
    net: int | None
    recorded_ms: int | None
    carried: bool


@dataclass(frozen=True)
class Diagnostic:
    venue: str
    day: str
    model_sha256: str
    at_ms: int
    reserved_paise: int
    pending_issuers: tuple[str, ...]
    sales: tuple[Sale, ...]

    @property
    def due_unpriced(self) -> tuple[Sale, ...]:
        return tuple(s for s in self.sales if s.due_ms <= self.at_ms and s.net is None)

    @property
    def net_paise(self) -> int | None:
        if any(s.net is None for s in self.sales):
            return None
        return sum(s.net for s in self.sales if s.net is not None)


def diagnostic(raw: dict, at_ms: int, *, ledger: IndiaLedger) -> Diagnostic:
    """Freeze only native accounting fields. Native validation normalizes a private copy of legacy books."""
    book = deepcopy(raw)
    if (
        book["venue"] not in INDIA
        or type(at_ms) is not int
        or type(book["updated_ms"]) is not int
        or not 0 <= book["updated_ms"] <= at_ms
    ):
        raise ValueError("invalid venue or report clock")
    ledger.validate(book)
    if any(d["at"] > at_ms for d in book["decisions"].values()):
        raise ValueError("decision after report clock")
    pending = tuple(
        sorted(
            ledger.LISTINGS[d["symbol"]]
            for d in book["decisions"].values()
            if d["state"] == "PENDING" and at_ms < d["expiry"]
        )
    )
    rows = []
    for section in ("carry", "trades"):
        for t in book[section]:
            evidence = t.get("evidence", [])
            recorded = evidence[-1]["recorded_ms"] if evidence else None
            rows.append(
                Sale(
                    t["symbol"],
                    ledger.LISTINGS[t["symbol"]],
                    t["opened_ms"],
                    t["buy"],
                    t["due_ms"],
                    t["closed_ms"],
                    t["sell"],
                    t["fees"],
                    t["realized"],
                    recorded,
                    section == "carry",
                )
            )
    return Diagnostic(
        book["venue"], book["day"], book["model"]["sha256"], at_ms, ledger.reserved(book), pending, tuple(rows)
    )


def issuer_warnings(left: Diagnostic, right: Diagnostic) -> tuple[str, ...]:
    """Cross-listing warnings carry no authority to net, block, or reserve."""
    if {left.venue, right.venue} != set(INDIA) or left.at_ms != right.at_ms:
        raise ValueError("expected concurrent independent diagnostics")

    def issuers(report: Diagnostic) -> set[str]:
        return set(report.pending_issuers) | {s.issuer for s in report.sales if s.net is None}

    return tuple(sorted(issuers(left) & issuers(right)))


def post_window(deadline: Diagnostic, latest: Diagnostic) -> tuple[Sale, ...]:
    """Identify subsequent verified settlements for unresolved deadline positions without rewriting the report."""
    if (deadline.venue, deadline.model_sha256) != (latest.venue, latest.model_sha256) or latest.at_ms < deadline.at_ms:
        raise ValueError("unrelated reports")
    current = {(s.symbol, s.opened_ms): s for s in latest.sales}
    settled = []
    for sale in deadline.sales:
        if sale.net is not None:
            continue
        update = current.get((sale.symbol, sale.opened_ms))
        if (
            update is None
            or (update.buy, update.due_ms, update.issuer) != (sale.buy, sale.due_ms, sale.issuer)
            or sale.closed_ms is not None
            and sale.closed_ms != update.closed_ms
        ):
            raise ValueError("unreconciled carry")
        if update.net is not None:
            posted = update.recorded_ms if update.recorded_ms is not None else update.closed_ms
            if posted is None or not deadline.at_ms < posted <= latest.at_ms:
                raise ValueError("unverified settlement time")
            settled.append(update)
    return tuple(settled)
