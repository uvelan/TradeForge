"""Dated cash feed diagnostics for a single saved coverage row. Never fills or orders."""

import json
from datetime import date, timedelta

from .. import db
from . import calendar, research_coverage as coverage, research_inputs
from .contracts import check, digest
from .research_contracts import CoverageQuery


def _schedule(conn, venue, day):
    suffix = venue + "/" + day.isoformat()
    row = conn.execute("SELECT payload FROM desk_policy WHERE key IN (?,?) ORDER BY key DESC LIMIT 1",
                       ("day/" + suffix, "auto-day/" + suffix)).fetchone()
    return calendar.resolve_schedule(venue, day, row)


def _reference(day, schedule, symbol, identity=None):
    identity = identity or {}
    return dict(day=day.isoformat() if day else None, symbol=symbol, session=None, source=None,
                status="missing", reason="unknown_day", missing=None, aligned_missing=None,
                calendar_id=digest(schedule.model_dump()) if schedule else None,
                issuer=identity.get("issuer"), isin=identity.get("isin"), indices=identity.get("indices", []),
                evidence=identity.get("evidence", []), index=None, adjusted_revision=None)


def _reject(row, reason, status="blocked"):
    return dict(row, status=status, reason=reason)


def _minutes(segments):
    return {t for a, b in segments for t in range(a, b, coverage.MINUTE)}


def _read(key, payload):
    data = json.loads(payload)
    check(digest(data) == key, "Session failed digest validation", 409)
    return dict(data, id=key)


def _prior(conn, query, current, identity, day, schedule, today):
    symbol = current["symbol"]
    keys = conn.execute(
        """SELECT h.id,coalesce(r.blocked,0) FROM market_hours h LEFT JOIN cash_revision r USING(id)
           WHERE h.venue=? AND h.provider=? AND h.symbol=? AND h.day=? AND h.basis='TRADE'
           ORDER BY h.id LIMIT 101""",
        (query.venue, query.provider, symbol, day.isoformat()),
    ).fetchall()
    row = _reference(day, schedule, symbol)
    if len(keys) > 100:
        return _reject(row, "too_many_revisions")
    result = coverage._row(conn, query, day, symbol, schedule, keys)
    row.update(issuer=result.issuer, isin=result.isin, evidence=result.evidence, indices=result.indices,
               missing=None if result.observed is None else result.expected - result.observed,
               revisions=result.revisions, session=result.session)
    if not result.session:
        return _reject(row, result.reason.lower(), result.status.lower())
    raw = conn.execute("SELECT payload FROM market_hours WHERE id=?", (result.session,)).fetchone()
    data = _read(result.session, raw[0])
    shift = (date.fromisoformat(current["day"]) - day).days * 86_400_000
    row.update(source=data["source"] if isinstance(data["source"], str) else None,
               aligned_missing=len(today.difference(b[0] + shift for b in data["bars"])))
    if result.status != "COMPLETE":
        return _reject(row, result.reason.lower(), result.status.lower())
    if not identity or identity.get("exclusion") or not result.issuer:
        return _reject(row, "no_dated_listing")
    if (result.issuer != identity["issuer"] or result.isin != identity["isin"]
            or result.day < identity["since"]):
        return _reject(row, "different_listing")
    if data["source"] != current["source"]:
        return _reject(row, "source_changed")
    if result.sector != identity["sector"] or not set(result.indices).intersection(identity["indices"]):
        return _reject(row, "stale_membership")
    row["adjusted_revision"] = research_inputs.split_series(data, identity)["id"]
    if any(result.day < ex for ex, _ in identity["actions"]):
        return _reject(row, "corporate_action")
    if row["aligned_missing"]:
        return _reject(row, "wall_clock_gap")
    return dict(row, status="matched", reason="ok")


def _sector(conn, query, day, schedule, identity, today):
    row = _reference(day, schedule, None, identity)
    if not identity or identity.get("exclusion") or not identity["sector"] or not identity["indices"]:
        return _reject(row, "missing_membership")
    rows = conn.execute(
        """SELECT h.id,h.payload,coalesce(r.blocked,0) FROM market_hours h
           LEFT JOIN cash_revision r USING(id) WHERE h.venue=? AND h.provider=? AND h.day=?
           AND h.basis='INDEX' ORDER BY h.id LIMIT 101""",
        (query.venue, query.provider, day.isoformat()),
    ).fetchall()
    if len(rows) > 100:
        return _reject(row, "too_many_indices")
    candidates, blocked = [], []
    for key, payload, disputed in rows:
        data = _read(key, payload)
        src = data["source"]
        if (isinstance(src, dict) and src.get("sector") == identity["sector"]
                and src.get("index") in identity["indices"]):
            (blocked if disputed else candidates).append(data)
    row["revisions"] = [s["id"] for s in candidates + blocked]
    if len(candidates) > 1 and not blocked:
        ranges = calendar.schedule_segments(schedule, day)
        if all(s.get("segments", [[s["start"], s["end"]]]) == ranges
               and isinstance(s["source"].get("reference"), str) and s["source"]["reference"].strip()
               and (s["venue"], s["day"], s["provider"], s["basis"]) ==
               (query.venue, day.isoformat(), query.provider, "INDEX") for s in candidates):
            row["prefix_candidates"] = [s["id"] for s in candidates]
            indices = {s["source"]["index"] for s in candidates}
            if len(indices) == 1:
                row["index"] = indices.pop()
    if len(candidates) != 1:
        if candidates or blocked:
            return _reject(row, "disputed_index", "disputed")
        return _reject(row, "no_sector_index", "missing")
    data = candidates[0]
    src = data["source"]
    row.update(index=src["index"], symbol=data["symbol"], source=src.get("reference"), session=data["id"])
    if (data["venue"], data["day"], data["provider"], data["basis"]) != (
            query.venue, day.isoformat(), query.provider, "INDEX"):
        return _reject(row, "index_identity")
    if not isinstance(row["source"], str) or not row["source"].strip():
        row["source"] = None
        return _reject(row, "missing_reference")
    if data.get("segments", [[data["start"], data["end"]]]) != calendar.schedule_segments(schedule, day):
        return _reject(row, "calendar_changed")
    stamps = {b[0] for b in data["bars"]}
    row["missing"] = row["aligned_missing"] = len(today - stamps)
    if stamps != today or len(stamps) != len(data["bars"]):
        return _reject(row, "index_gaps", "partial")
    return dict(row, status="matched", reason="ok")


def inspect(session, saved, row):
    """Recheck a saved price receipt against the current evidence in one read snapshot."""
    query = CoverageQuery.model_validate(saved["query"])
    day = date.fromisoformat(session["day"])
    day_cursor = day
    prior, blockers = [], list(row["strict_blockers"])
    listing_start = None
    supported = query.provider in ("KITE_" + query.venue, "UPSTOX")
    with db.transaction() as conn:
        conn.execute("BEGIN")
        schedule = _schedule(conn, query.venue, day)
        anchor = _reference(day, schedule, None)
        if not supported:
            reason = "unsupported_provider"
        elif not schedule or schedule.closed or anchor["calendar_id"] != row["calendar_id"]:
            reason = "calendar_changed"
        else:
            reason = None
        if reason:
            blockers.append(reason)
            sector = _reject(anchor, reason)
        else:
            today = _minutes(calendar.schedule_segments(schedule, day))
            identity = research_inputs.issuer_at(query.venue, session["symbol"], session["day"],
                                                 session["start"], archival=query.clock == "PUBLISHED",
                                                 lifecycle=True, connection=conn)
            if not identity or identity.get("exclusion") or identity["evidence"] != row["evidence"]:
                blockers.append("listing_unavailable_or_changed")
                identity = None
            sector = _sector(conn, query, day, schedule, identity, today)
            if identity and query.clock == "RECEIVED":
                listing_start = identity["since"]
            if sector["status"] != "matched":
                blockers.append(sector["reason"])
            for _ in range(62):
                day_cursor -= timedelta(days=1)
                schedule = _schedule(conn, query.venue, day_cursor)
                if schedule is None:
                    break
                if schedule.closed:
                    continue
                item = _prior(conn, query, session, identity, day_cursor, schedule, today)
                if (item["status"] == "matched" and sector["index"]
                        and sector["index"] not in item["indices"]):
                    item = _reject(item, "stale_membership")
                prior.append(item)
                if len(prior) == 5:
                    break
        while len(prior) < 5:
            prior.append(_reject(_reference(None, None, session["symbol"]), reason or "unknown_day", "unknown"))
    for n, item in enumerate(prior, 1):
        if item["status"] != "matched":
            blockers.append(f"T-{n} {item['reason']}")
    data = dict(venue=query.venue, provider=query.provider, prior=prior, sector=sector,
                eligible=not blockers, blockers=blockers, order_authority=False,
                current=session["id"], clock=query.clock, listing_start=listing_start)
    return dict(data, id=digest(data))


def at_cutoff(feed, cutoff, sector_data):
    """Prior history is fixed. Never use the current day's eventual completeness as a veto."""
    sector = feed["sector"]
    blockers = [b for b in feed["blockers"] if b not in ("MINUTE_GAPS", "index_gaps")]
    sector_prefix = None
    candidates = sector.get("prefix_candidates")
    revisions = candidates or ([sector["session"]] if sector["status"] in ("matched", "partial") else [])
    if revisions:
        items = sector_data if isinstance(sector_data, list) else [sector_data]
        check([s["id"] for s in items] == revisions, "Sector revision changed", 409)
        data = items[0]
        segments = data.get("segments", [[data["start"], data["end"]]])
        expected = {t for t in _minutes(segments) if t < cutoff}
        prefixes = set()
        for item in items:
            bars = [bar for bar in item["bars"] if bar[0] + coverage.MINUTE <= cutoff]
            if not expected or len(bars) != len(expected) or {b[0] for b in bars} != expected:
                blockers.append("index_gaps")
                break
            prefixes.add(digest([item["source"], item["symbol"], item["scale"], bars]))
        else:
            if len(prefixes) == 1:
                sector_prefix = prefixes.pop()
                if candidates:
                    blockers = [reason for reason in blockers if reason != "disputed_index"]
    context = dict(cutoff_ms=cutoff, prior=[r["session"] for r in feed["prior"]],
                   venue=feed["venue"], provider=feed["provider"], sector_prefix=sector_prefix,
                   evidence=sector["evidence"], eligible=not blockers, blockers=blockers)
    return dict(context, id=digest(context))
