"""A dated inventory of observed M1 history, never a decision-time eligibility filter."""

import json
from collections import Counter, defaultdict
from datetime import date, timedelta

from .. import db
from . import calendar, research_inputs
from .contracts import check, digest
from .research_contracts import CoverageReport, CoverageRow

MINUTE = 60000
MAX_ROWS = 500
MAX_REVISIONS = 1000


def _gaps(segments, observed):
    gaps = []
    for start, end in segments:
        for t in range(start, end, MINUTE):
            if t in observed:
                continue
            if gaps and gaps[-1][1] == t:
                gaps[-1][1] += MINUTE
            else:
                gaps.append([t, t + MINUTE])
    return gaps


def _price_status(row, keys, segments, identity, query, conn):
    """Prefer one undisputed complete revision. Never union separate partial pages."""
    if not keys:
        row.update(status="MISSING", reason="NO_SESSION", observed=0, gaps=segments)
        return
    candidates = []
    for key, blocked in keys:
        if blocked:
            continue
        raw = conn.execute("SELECT payload FROM market_hours WHERE id=?", (key,)).fetchone()
        item = json.loads(raw[0])
        check(digest(item) == key and item["venue"] == query.venue and item["provider"] == query.provider
              and item["day"] == row["day"] and item["symbol"] == row["symbol"]
              and item["basis"] == "TRADE" and item["scale"] == 100, "Session identity changed", 409)
        if identity and query.provider == "UPSTOX" and item["source"] != query.venue + "_EQ|" + identity["isin"]:
            row.update(status="DISPUTED", reason="ISIN_MISMATCH")
            return
        if item.get("segments", [[item["start"], item["end"]]]) != segments:
            row.update(status="DISPUTED", reason="CALENDAR_CHANGED")
            return
        observed = {bar[0] for bar in item["bars"]}
        gaps = _gaps(segments, observed)
        missing = sum((end - start) // MINUTE for start, end in gaps)
        check(len(observed) == len(item["bars"]) == row["expected"] - missing, "Off-grid minutes", 409)
        candidates.append((key, len(observed), gaps))
    if not candidates:
        row.update(status="DISPUTED", reason="QUARANTINED")
        return
    complete = [c for c in candidates if not c[2]]
    if len(complete) > 1 or (not complete and len(candidates) > 1):
        row.update(status="DISPUTED", reason="AMBIGUOUS_REVISION")
        return
    key, count, gaps = (complete or candidates)[0]
    row.update(session=key, observed=count, gaps=gaps, status="PARTIAL" if gaps else "COMPLETE",
               reason="MINUTE_GAPS" if gaps else "ALL_MINUTES")


def _row(conn, query, day, symbol, schedule, keys):
    row = dict(day=day.isoformat(), symbol=symbol, expected=None, observed=None,
               calendar_id=digest(schedule.model_dump()) if schedule else None,
               revisions=[key for key, _ in keys])
    if schedule is None:
        return CoverageRow(**row, status="UNKNOWN_CALENDAR", reason="CALENDAR_REQUIRED",
                           strict_blockers=["CALENDAR_REQUIRED"])
    if schedule.closed:
        row.update(expected=0, observed=0 if not keys else None)
        return CoverageRow(**row, status="INELIGIBLE", reason="CLOSED", strict_blockers=["CLOSED"])
    segments = calendar.schedule_segments(schedule, day)
    row["expected"] = sum((b - a) // MINUTE for a, b in segments)
    archival = query.clock == "PUBLISHED"
    identity = research_inputs.issuer_at(query.venue, symbol, row["day"], segments[0][0],
                                         archival=archival, connection=conn, lifecycle=True)
    blockers = ["RETROSPECTIVE"] if archival else []
    if identity:
        row.update({k: identity[k] for k in ("issuer", "isin", "sector", "indices", "evidence", "actions")})
        if identity["exclusion"]:
            reason = identity["exclusion"]
            row.update(expected=0, observed=None if keys else 0)
            if keys:
                blockers.append("UNEXPECTED_PRICES")
            return CoverageRow(**row, status="INELIGIBLE", reason=reason,
                               strict_blockers=blockers + [reason])
        if not identity["sector"] or not identity["indices"]:
            blockers.append("MISSING_UNIVERSE")
        if any(ex == row["day"] for ex, _ in identity["actions"]):
            blockers.append("CORPORATE_ACTION")
    else:
        blockers.append("NO_DATED_LISTING")
    _price_status(row, keys, segments, identity, query, conn)
    if row["status"] != "COMPLETE":
        blockers.append(row["reason"])
    return CoverageRow(**row, strict_blockers=blockers)


def inspect(query):
    first, last = date.fromisoformat(query.start), date.fromisoformat(query.end)
    days = (last - first).days + 1
    check(days * len(query.symbols) <= MAX_ROWS, "Select at most 500 symbol-days including closed days")
    placeholders = ",".join("?" for _ in query.symbols)
    rows = []
    with db.transaction() as conn:
        # One consistent snapshot across calendar, identity and price revisions.
        conn.execute("BEGIN")
        found = conn.execute(
            f"""SELECT h.day,h.symbol,h.id,coalesce(r.blocked,0)
            FROM market_hours h LEFT JOIN cash_revision r USING(id)
            WHERE h.venue=? AND h.provider=? AND h.basis='TRADE'
            AND h.day BETWEEN ? AND ? AND h.symbol IN ({placeholders})
            ORDER BY h.day,h.symbol,h.id LIMIT ?""",
            (query.venue, query.provider, query.start, query.end, *query.symbols, MAX_REVISIONS + 1),
        ).fetchall()
        check(len(found) <= MAX_REVISIONS, "Too many history revisions. Narrow the selection")
        grouped = defaultdict(list)
        for day, symbol, key, blocked in found:
            grouped[day, symbol].append((key, blocked))
        for i in range(days):
            day = first + timedelta(days=i)
            suffix = query.venue + "/" + day.isoformat()
            policy = conn.execute("SELECT payload FROM desk_policy WHERE key IN (?,?) ORDER BY key DESC LIMIT 1",
                                  ("day/" + suffix, "auto-day/" + suffix)).fetchone()
            schedule = calendar.resolve_schedule(query.venue, day, policy)
            for symbol in query.symbols:
                rows.append(_row(conn, query, day, symbol, schedule, grouped[day.isoformat(), symbol]))
    return CoverageReport(query=query, rows=rows, counts=dict(Counter(r.status for r in rows)))
