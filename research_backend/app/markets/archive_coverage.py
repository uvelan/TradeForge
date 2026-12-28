"""Read-only, bounded gap planning. Only acquisition.enqueue_gaps publishes work."""
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
import json
from typing import Literal, get_args

from pydantic import Field

from ..historical_import import FEED
from ..indicator_coverage import MarketSchedule, open_intervals
from . import calendar, daily_store, imports, providers, sources, tape
from .contracts import FX, IST, Input, check, digest

DAY = timedelta(days=1)
BI5_SYMBOLS = get_args(imports.FXRange.model_fields["symbol"].annotation)


class Hours(Input):
    symbol: str
    start: str
    end: str
    first_hour: int = Field(ge=0, le=23, default=0)
    last_hour: int = Field(ge=0, le=23, default=23)


class Selection(Input):
    kind: Literal["FX", "INDIA"]
    start: str
    end: str
    assets: list[sources.Stock] = Field(default_factory=list, max_length=12)
    registry_id: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    fx: Hours | None = None


class Confirmation(Input):
    selection: Selection
    preview: str = Field(pattern="^[a-f0-9]{64}$")
    confirm: bool


def _row(venue, symbol, day, provider, frame, *, isin=None, **extras):
    return dict(venue=venue, symbol=symbol, day=str(day), provider=provider, timeframe=frame,
                isin=isin, queueable=False, first=None, last=None, missing=None,
                missing_unit={"M1": "minutes", "D1": "days", "HOUR": "hours"}[frame],
                permitted_use="Research only, provider rights unverified",
                publication_delay_ms=None, **extras)


def _iso(ms, zone):
    return datetime.fromtimestamp(ms / 1000, zone).isoformat(timespec="milliseconds")


def _daily(conn, venue, symbol, req):
    """One reference per day, provider and price basis. No daily bar can satisfy an intraday gap."""
    observed = {}
    revisions = conn.execute("""SELECT d.* FROM daily_research d
        WHERE venue=? AND symbol=? AND kind='HISTORY' AND NOT EXISTS (
            SELECT 1 FROM daily_research r WHERE r.venue=d.venue AND r.symbol=d.symbol
            AND r.kind=d.kind AND r.name=d.name AND r.revision>d.revision)
        ORDER BY created DESC,id LIMIT 51""", (venue, symbol))
    for i, revision in enumerate(revisions):
        check(i < 50, "More than 50 daily series for a symbol. Narrow the archive first.", 409)
        data = daily_store.unpack(revision)["data"]
        for bar in data["bars"]:
            day = bar["date"]
            if req.start <= day <= req.end:
                observed.setdefault((day, data["provider"], data["basis"]), revision["id"])
    for (day, provider, basis), pin in sorted(observed.items()):
        yield dict(_row(venue, symbol, day, provider, "D1", basis=basis, evidence=pin),
                   status="REFERENCE", first=day, last=day, missing=0,
                   reason=f"Daily {basis} reference only. No intraday coverage or listing verification.")


def _calendar(conn, venue, days):
    # Manual overrides take precedence over automatic ones, matching calendar.schedule.
    overrides = {}
    for prefix in ("auto-day/", "day/"):
        base = prefix + venue + "/"
        for key, payload in conn.execute("SELECT key,payload FROM desk_policy WHERE key BETWEEN ? AND ?",
                                         (base + str(days[0]), base + str(days[-1]))):
            overrides[key[len(base):]] = {"key": key, "payload": payload}
    return {day: calendar.resolve_schedule(venue, day, overrides.get(str(day))) for day in days}


def _cash_data(conn, req, asset):
    sessions = defaultdict(list)
    records = conn.execute("""SELECT h.id,h.day,h.payload,r.blocked FROM market_hours h
        LEFT JOIN cash_revision r ON r.id=h.id
        WHERE h.venue=? AND h.symbol=? AND h.day BETWEEN ? AND ? AND h.basis='TRADE'
        ORDER BY h.day,h.id LIMIT 501""", (asset.venue, asset.symbol, req.start, req.end))
    for i, row in enumerate(records):
        check(i < 500, "Too many trade revisions. Preview a shorter date range.")
        body = json.loads(row["payload"])
        check(digest(body) == row["id"] and body["day"] == row["day"] and body["basis"] == "TRADE"
              and body["venue"] == asset.venue and body["symbol"] == asset.symbol,
              "Stored minute evidence failed validation", 409)
        sessions[row["day"]].append(dict(body, id=row["id"], blocked=row["blocked"]))
    return sessions


def _references(asset, day, revisions):
    """Other trade feeds are useful context but have no Upstox listing proof."""
    for rev in revisions:
        if rev["provider"] == "UPSTOX":
            continue
        row = _row(asset.venue, asset.symbol, day, rev["provider"], "M1", evidence=rev["id"])
        if rev["blocked"] != 0:
            yield dict(row, status="DISPUTED", reason="Review quarantined or unindexed history first.")
        else:
            yield dict(row, first=_iso(rev["bars"][0][0], IST), last=_iso(rev["bars"][-1][0], IST),
                       status="REFERENCE", reason="Separate trade revision. No Upstox identity or coverage.")


def _cash_row(item, day, asset, revisions, listing_ok):
    row = _row(asset.venue, asset.symbol, day, "UPSTOX", "M1", isin=asset.isin,
               calendar=digest(item.model_dump()) if item else None,
               revisions=digest([(r["id"], r["blocked"]) for r in revisions]))
    if not item:
        return dict(row, status="UNKNOWN_CALENDAR", reason="Verify exchange hours before downloading.")
    if item.closed:
        return dict(row, status="CLOSED", reason="Exchange closure recorded.")
    if not listing_ok:
        return dict(row, status="IDENTITY_MISMATCH", reason="No matching dated listing for this day.")
    segments = calendar.schedule_segments(item, day)
    minutes = {ms for a, b in segments for ms in range(a, b, 60_000)}
    # Never bridge alternate providers, pricing conventions or disputed revisions.
    eligible = [r for r in revisions if r["provider"] == "UPSTOX" and r["blocked"] == 0]
    if any(r["blocked"] is None for r in revisions) or (any(r["blocked"] for r in revisions) and not eligible):
        return dict(row, status="DISPUTED", reason="Review quarantined or unindexed history first.")
    if any(r["source"] != asset.key for r in eligible):
        return dict(row, status="IDENTITY_MISMATCH", reason="Stored Upstox instrument differs from the ISIN.")
    if not eligible:
        return dict(row, status="MISSING", reason="No matching Upstox minute history.",
                    queueable=True, missing=len(minutes))
    # Prefer the largest single valid revision. A partial prefix may claim zero missing at its cutoff.
    valid = []
    for rev in eligible:
        stamps = [bar[0] for bar in rev["bars"]]
        if (rev["start"] == segments[0][0] and rev.get("end") == segments[-1][1]
                and rev.get("segments", [[rev["start"], rev["end"]]]) == segments
                and stamps and stamps == sorted(set(stamps)) and minutes.issuperset(stamps)
                and stamps[-1] + 60_000 <= rev["through"] <= rev["end"]):
            valid.append((len(stamps), rev["through"], rev["id"], stamps))
    if not valid:
        return dict(row, status="DISPUTED", reason="Stored session differs from the current calendar.")
    n, through, pin, stamps = max(valid)
    complete = n == len(minutes) and through == segments[-1][1]
    return dict(row, first=_iso(stamps[0], IST), last=_iso(stamps[-1], IST),
                evidence=pin, missing=len(minutes) - n, queueable=not complete,
                status="COMPLETE" if complete else "PARTIAL",
                reason="Full session on this feed." if complete else "Request this session again for missing minutes.")


def _cash(conn, req, days):
    assets = req.assets
    check(assets and not req.fx and len({a.venue for a in assets}) == 1 and assets[0].venue != "FX",
          "Choose one Indian exchange and 1 to 12 instruments")
    check(len({a.symbol for a in assets}) == len({a.isin for a in assets}) == len(assets),
          "Use distinct symbols and ISINs")
    venue = assets[0].venue
    schedules = _calendar(conn, venue, days)
    listings = defaultdict(list)
    if req.registry_id:
        report = tape.read_report(conn, req.registry_id)
        check("listings" in report, "Choose a dated listing register", 409)
        for listing in report["listings"]:
            if listing["venue"] == venue:
                listings[(listing["symbol"], listing["isin"])].append(listing)
    rows, pages = [], []
    for asset in sorted(assets, key=lambda a: a.symbol):
        sessions = _cash_data(conn, req, asset)
        bindings = listings[asset.symbol, asset.isin]
        last_page = None
        for day, item in schedules.items():
            label = str(day)
            listing = next((r for r in bindings if r["start"] <= label and
                            (not r["end"] or label < r["end"])), None)
            row = _cash_row(item, day, asset, sessions[label], not req.registry_id or bool(listing))
            rows.append(row)
            rows.extend(_references(asset, label, sessions[label]))
            if not row["queueable"]:
                last_page = None
            elif last_page and (day - date.fromisoformat(last_page["start"])).days < 27 and (
                    not listing or listing["start"] <= last_page["start"]):
                last_page["end"] = label
            else:
                last_page = dict(asset.model_dump(), start=label, end=label, recover=False, registry_id=req.registry_id)
                pages.append(["india", last_page])
        rows.extend(_daily(conn, venue, asset.symbol, req))
    return rows, pages


def _fx(conn, req, days):
    fx = req.fx
    check(fx and not req.assets and not req.registry_id and fx.symbol in set(FX).union(BI5_SYMBOLS)
          and fx.start == req.start and fx.end == req.end and fx.first_hour <= fx.last_hour,
          "Choose one FX instrument with matching UTC dates and hours")
    start = int(datetime.combine(days[0], time(), UTC).timestamp())
    end = start + len(days) * 86400
    intervals = open_intervals(start, end, MarketSchedule(kind="forex_weekly"))
    claims = defaultdict(list)
    for claim in conn.execute("""SELECT source_start,source_end,source_sha256,manifest
            FROM historical_imports WHERE feed_id=? AND symbol=? AND source_start<? AND source_end>?
            ORDER BY source_start,source_end""", (FEED, fx.symbol, end, start)):
        lo, hi = claim["source_start"], claim["source_end"]
        for stamp in range(max(start, lo // 3600 * 3600), min(end, hi), 3600):
            claims[stamp].append(claim)
    rows, pages = [], []
    for offset, day in enumerate(days):
        page = None
        for hour in range(fx.first_hour, fx.last_hour + 1):
            stamp = start + offset * 86400 + hour * 3600
            row = _row("FX", fx.symbol, day, "DUKASCOPY", "HOUR", hour=hour)
            if claims[stamp]:
                items = claims[stamp]
                item = items[0]
                row["evidence"] = digest([tuple(r) for r in items])
                if len(items) != 1 or item["source_start"] != stamp or item["source_end"] != stamp + 3600:
                    row.update(status="OVERLAP", reason="Overlapping import. Review the original archive.")
                else:
                    quality = json.loads(item["manifest"]).get("quality", {})
                    row.update(status="CLAIMED", reason="Hour registered. Tick completeness unverified.", missing=0)
                    if stamp * 1000 <= quality.get("first_ms", 0) <= quality.get("last_ms", 0) < (stamp+3600)*1000:
                        row.update(first=_iso(quality["first_ms"], UTC), last=_iso(quality["last_ms"], UTC))
            elif fx.symbol not in BI5_SYMBOLS:
                row.update(status="UNSUPPORTED", reason="The hour importer does not support this symbol.")
            elif not intervals or not any(a <= stamp < b for a, b in intervals):
                row.update(status="CLOSED", reason="Outside the configured weekly FX session.")
            else:
                row.update(status="MISSING", queueable=True, missing=1, reason="No matching hour registered.")
                if page is None or page["last_hour"] + 1 != hour:
                    page = dict(symbol=fx.symbol, start=str(day), end=str(day), first_hour=hour, last_hour=hour)
                    pages.append(["fx", page])
                else:
                    page["last_hour"] = hour
            rows.append(row)
    rows.extend(_daily(conn, "FX", fx.symbol, req))
    return rows, pages


def _pin_pages(rows, pages):
    # Pin just this page's observations. A successful sibling page must not
    # invalidate the rest of the batch. Include reference rows for these dates.
    by_day = defaultdict(list)
    for row in rows:
        by_day[row["symbol"], row["day"]].append(row)
    for name, args in pages:
        evidence = []
        day = date.fromisoformat(args["start"])
        while day <= date.fromisoformat(args["end"]):
            for row in by_day[args["symbol"], str(day)]:
                if "hour" not in row or args["first_hour"] <= row["hour"] <= args["last_hour"]:
                    evidence.append(row)
            day += DAY
        yield [name, args, {"coverage_v1": digest([name, args, evidence])}]


def build(conn, req):
    first, last = sources.span(req.start, req.end, 90)
    fx = req.kind == "FX"
    today = datetime.fromtimestamp(providers.now() / 1000, UTC if fx else IST).date()
    check(first.year >= (2000 if fx else 2022) and last < today, "Choose supported, completed dates")
    days = [first + i * DAY for i in range((last - first).days + 1)]
    rows, pages = (_fx if fx else _cash)(conn, req, days)
    pages = list(_pin_pages(rows, pages))
    return dict(preview=digest(["coverage-v1", req.model_dump(), rows, pages]), rows=rows,
                queueable=sum(r["queueable"] for r in rows), counts=Counter(r["status"] for r in rows)), pages


def still_current(conn, payload):
    """Any change to this page's evidence, identity or eligible range requires fresh consent."""
    name, args, _ = payload
    dates = dict(start=args["start"], end=args["end"])
    if name == "fx":
        req = Selection(kind="FX", fx=Hours.model_validate(args), **dates)
    elif name == "india":
        asset = sources.Stock(**{key: args[key] for key in ("venue", "symbol", "isin")})
        req = Selection(kind="INDIA", assets=[asset], registry_id=args["registry_id"], **dates)
    else:
        return False
    _, pages = build(conn, req)
    return pages == [payload]
