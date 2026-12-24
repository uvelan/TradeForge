"""Append-only day sets for the offline instrument preview. No provider access."""
from datetime import UTC, date, datetime, time
import re
import sqlite3
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import Field, model_validator

from .. import db
from ..indicator_coverage import MarketSchedule, open_intervals
from . import acquisition, archive_coverage, calendar, providers, tape
from .contracts import Input, Instrument, canonical, check, digest


class RegistryRoute(APIRoute):
    """Validation must not echo a pasted credential or malformed alias."""
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def validated(request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(422, "Check the instrument, provider alias and numeric fields.") from None

        return validated


router = APIRouter(prefix="/instruments", route_class=RegistryRoute)
KIND = "INSTRUMENTS_V1"
Key = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Provider = Literal["MT5", "OANDA_PRACTICE", "KITE", "UPSTOX"]
Alias = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.|-]{0,23}$")]
BASELINE = ("EURUSD", "GBPUSD", "AUDUSD", "NZDUSD")


class Declaration(Instrument):
    provider: Provider
    provider_symbol: Alias
    isin: str | None = Field(default=None, pattern=r"^IN[A-Z0-9]{9}[0-9]$")
    tick_size: int = Field(ge=1, le=10**8)
    lot_size: int = Field(ge=1, le=10**8)
    quantity_step: int = Field(ge=1, le=10**8)
    order_types: list[Literal["MARKET", "LIMIT", "STOP"]] = Field(max_length=3)
    settlement: Literal["UNKNOWN", "FX_SPOT", "CASH_T0", "CASH_T1"]
    permitted_use: Literal["UNKNOWN", "RESEARCH", "PAPER"]
    publication_delay_ms: int | None = Field(ge=0, le=86_400_000)
    fx_schedule: Literal["UNKNOWN", "NEW_YORK_17"] = "UNKNOWN"

    @model_validator(mode="after")
    def mapping(self):
        if len(self.order_types) != len(set(self.order_types)):
            raise ValueError("Duplicate order type")
        if self.venue == "FX":
            if self.isin or self.settlement not in ("UNKNOWN", "FX_SPOT"):
                raise ValueError("Invalid FX identity or settlement")
            valid = (
                self.provider == "MT5" and re.fullmatch(
                    self.symbol + r"(?:[._-][a-zA-Z0-9]{1,12})?", self.provider_symbol, re.I | re.ASCII)
                or self.provider == "OANDA_PRACTICE" and self.provider_symbol == providers.pair(self.symbol)
            )
        else:
            if not self.isin or self.quantity_step != 1 or self.lot_size != 1:
                raise ValueError("Use an Indian cash ISIN with whole shares")
            if self.settlement == "FX_SPOT" or self.fx_schedule != "UNKNOWN":
                raise ValueError("Invalid Indian calendar or settlement")
            valid = (
                self.provider == "KITE" and re.fullmatch("[1-9][0-9]{0,9}", self.provider_symbol)
                and int(self.provider_symbol) < 2**32
                or self.provider == "UPSTOX" and self.provider_symbol == self.venue + "_EQ|" + self.isin
            )
        if not valid:
            raise ValueError("Provider or alias does not match the instrument")
        return self


class Registration(Input):
    day: str = Field(pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}$")
    instruments: list[Declaration] = Field(min_length=1, max_length=4)
    listings_id: Key | None = None
    expected_id: Key | None = None
    confirm_listings: bool = False

    @model_validator(mode="after")
    def unique(self):
        date.fromisoformat(self.day)
        seen = set()
        for item in self.instruments:
            keys = {("symbol", item.venue, item.symbol),
                    ("mapping", item.provider, item.provider_symbol.upper())}
            if item.isin:
                keys.add(("isin", item.venue, item.isin))
            if keys & seen:
                raise ValueError("Duplicate listing or provider mapping")
            seen.update(keys)
        return self


def snapshot(conn, item, day):
    """Pin effective intervals, without promoting historic weekday assumptions."""
    segments, reference, evidence = [], None, None
    if item.venue == "FX":
        if item.fx_schedule == "NEW_YORK_17":
            reference = item.provider + " · declared New York 17:00"
            schedule = MarketSchedule(kind="forex_weekly")
            evidence = schedule.model_dump()
            first = int(datetime.combine(day, time(), UTC).timestamp())
            segments = [[a * 1000, b * 1000] for a, b in open_intervals(first, first + 86400, schedule)]
    else:
        rule = archive_coverage._calendar(conn, item.venue, [day])[day]
        if rule:
            evidence = rule.model_dump()
            reference = (rule.reference if re.fullmatch(r"CMTR[0-9]{5}", rule.reference)
                         else "Local notice " + digest(rule.reference)[:12])
            if not rule.closed:
                segments = calendar.schedule_segments(rule, day)
    version = digest([item.venue, str(day), reference, evidence, segments])
    return dict(status="OPEN" if segments else "CLOSED" if evidence else "UNKNOWN",
                reference=reference, segments=segments, digest=version,
                session_id=digest([item.venue, str(day), version]))


def _listings(conn, key, day):
    if not key:
        return {}
    receipt = tape.read_report(conn, key)
    check("listings" in receipt and digest(["LISTINGS", {"listings": receipt["listings"]}]) == key,
          "Expected a listing receipt", 409)
    try:
        register = acquisition.Register(listings=receipt["listings"])
    except ValueError:
        raise HTTPException(409, "Invalid listing receipt") from None
    return {(v.venue, v.symbol): v for v in register.listings
            if v.start <= day and (v.end is None or day < v.end)}


def _listing_issue(item, listing):
    if not listing:
        return "UNKNOWN_LISTING"
    if listing.isin != item.isin:
        return "IDENTITY_MISMATCH"
    # A legacy listing may hold free text or a URL with credentials. Do not copy
    # its source into the new receipt, even as a display label.
    try:
        url = urlsplit(listing.source)
        if (not url.hostname or url.username is not None or url.password is not None
                or url.query or url.fragment or "\\" in listing.source or url.port == 0):
            return "UNVERIFIED_MAPPING"
    except ValueError:
        return "UNVERIFIED_MAPPING"
    if item.provider == "KITE" and listing.provider_id != item.provider_symbol:
        return "UNVERIFIED_MAPPING"


def _entry(conn, item, day, listings_id, listings):
    reasons = []
    if item.venue == "FX":
        if item.symbol not in BASELINE:
            reasons.append("UNSUPPORTED_PAIR")
    else:
        issue = _listing_issue(item, listings.get((item.venue, item.symbol)))
        if issue:
            reasons.append(issue)
    hours = snapshot(conn, item, day)
    if hours["status"] != "OPEN":
        reasons.append("CLOSED" if hours["status"] == "CLOSED" else "UNKNOWN_CALENDAR")
    if item.settlement == "UNKNOWN":
        reasons.append("UNKNOWN_SETTLEMENT")
    elif item.settlement == "CASH_T0":
        # Ordinary cash notices and listings do not establish this segment.
        reasons.append("UNVERIFIED_SETTLEMENT_SEGMENT")
    if not item.order_types:
        reasons.append("NO_ORDER_TYPES")
    if item.permitted_use != "PAPER":
        reasons.append("USE_NOT_PERMITTED")
    if item.publication_delay_ms != 0:
        reasons.append("UNKNOWN_DELAY" if item.publication_delay_ms is None else "DELAYED")
    identity = digest([item.venue, item.isin or item.symbol])
    metadata = item.model_dump() | dict(order_types=sorted(item.order_types), scale=item.scale,
                                       currency=item.currency, issuer_id=item.isin, identity=identity)
    mapping = digest([KIND, metadata, listings_id if item.isin else None])
    return dict(metadata, calendar=hours, reasons=reasons, mapping_version=mapping)


def current_id(conn, day):
    # Index by day. Use the migration's insertion sequence to break same-ms ties,
    # without a mutable pointer or a PostgreSQL projection of all desk reports.
    sequence = "rowid" if isinstance(conn, sqlite3.Connection) else "_tf_rowid"
    row = conn.execute(f"""SELECT id FROM desk_report WHERE kind=?
        ORDER BY created DESC, {sequence} DESC LIMIT 1""", (KIND + "/" + day,)).fetchone()
    return row[0] if row else None


def read(conn, key):
    check(key, "No registry for this date", 404)
    result = tape.read_report(conn, key)
    check(result.get("version") == 1 and "instruments" in result and isinstance(result.get("day"), str)
          and digest([KIND + "/" + result["day"], {k: v for k, v in result.items() if k != "id"}]) == key,
          "Expected an instrument registry", 409)
    return result


@router.post("/register")
def register(req: Registration):
    return _register(req)


def _register(req: Registration, guard=None):
    # One serialized transaction pins the winning calendar, listing evidence and predecessor.
    day = date.fromisoformat(req.day)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = current_id(conn, req.day)
        prior = read(conn, current) if current else None
        listings = _listings(conn, req.listings_id, day)
        entries = [_entry(conn, item, day, req.listings_id, listings) for item in req.instruments]
        if guard is not None:
            guard(conn, current, entries)
        if prior and prior["listings_id"] == req.listings_id and prior["instruments"] == entries:
            return prior
        check(req.expected_id == current, "Registry changed. Reload this day before replacing it.", 409)
        if prior and prior["listings_id"] != req.listings_id and any(r["isin"] for r in prior["instruments"]):
            check(req.confirm_listings, "Confirm the changed listing evidence for the entire day.", 409)
        stamp = providers.now()
        check(not prior or stamp >= prior["created_ms"], "Registration clock moved backwards", 409)
        payload = dict(version=1, day=req.day, listings_id=req.listings_id, previous_id=current,
                       created_ms=stamp, instruments=entries, order_authority=False,
                       evidence="OPERATOR_DECLARED")
        kind = KIND + "/" + req.day
        key = digest([kind, payload])
        conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (key, kind, stamp, canonical(payload)))
        return dict(payload, id=key)


@router.get("")
def latest(day: str):
    try:
        check(day == date.fromisoformat(day).isoformat(), "Use YYYY-MM-DD")
    except ValueError:
        raise HTTPException(422, "Use YYYY-MM-DD") from None
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return read(conn, current_id(conn, day))


@router.get("/{key}")
def pinned(key: Key):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return read(conn, key)
