"""Point-in-time cash identities and provider-scoped replay history."""

import json
from datetime import date, timedelta
from fractions import Fraction

from .. import db
from . import calendar, history
from . import company_history as companies
from .contracts import check, digest, timestamp

BROKERS = {"KITE_NSE", "KITE_BSE", "UPSTOX"}


def issuer_at(venue, symbol, day, at, *, archival=False, connection=None, lifecycle=False):
    """Reconstruct original publications only when explicitly running archive diagnostics."""
    if connection is None:
        with db.transaction() as conn:
            conn.execute("BEGIN")
            return issuer_at(venue, symbol, day, at, archival=archival, connection=conn, lifecycle=lifecycle)
    kind = companies.LINK + venue + "/" + symbol
    links = connection.execute("SELECT id,payload FROM desk_report WHERE kind=? LIMIT 513", (kind,)).fetchall()
    check(len(links) <= companies.LIMIT, "Ambiguous issuer links", 409)
    matches = []
    ended = []
    for link in links:
        body = json.loads(link["payload"])
        check(link["id"] == digest([kind, body]), "Issuer link changed", 409)
        issuer = body["issuer_id"]
        versions = companies._load(connection, issuer, None if archival else at)
        # Never project a later correction back over an earlier publication.
        heads = {}
        for row in versions:
            if timestamp(row["published"]) <= at:
                if row["replaces"] != heads.get(row["key"], {}).get("id"):
                    return None
                heads[row["key"]] = row
        active = [v for v in heads.values() if companies._project(v, day)["active"]]
        if lifecycle:
            for r in heads.values():
                if (r["kind"] == "LISTING" and r["venue"] == venue and r["symbol"] == symbol
                        and r["end"] and r["end"] <= day):
                    ended.append(dict(issuer=issuer, isin=r["isin"], until=r["end"], sector=None,
                                      indices=[], actions=[], evidence=[r["id"]], exclusion=r["end_reason"]))
        for listing in active:
            if (listing["kind"], listing.get("venue"), listing.get("symbol")) != ("LISTING", venue, symbol):
                continue
            isin = listing["isin"]
            suspended = any(r["kind"] == "SUSPENSION" and r["venue"] == venue and r["isin"] == isin
                            for r in active)
            if suspended and not lifecycle:
                return None
            matches.append(
                {
                    "issuer": issuer,
                    "isin": isin,
                    "since": listing["start"],
                    **({"exclusion": "SUSPENDED" if suspended else None,
                        "adjustments": [r for r in active if r["kind"] == "ACTION"
                                        and r["isin"] == isin and r["action"] in ("SPLIT", "BONUS")]}
                       if lifecycle else {}),
                    "sector": next((r["sector"] for r in active if r["kind"] == "SECTOR"), None),
                    "indices": sorted(
                        r["index"]
                        for r in active
                        if r["kind"] == "MEMBERSHIP" and r["venue"] == venue and r["isin"] == isin
                    ),
                    "actions": [
                        [r["ex_date"], r["action"]]
                        for r in active
                        if r["kind"] == "ACTION" and r["isin"] == isin
                    ],
                    "evidence": sorted(r["id"] for r in active),
                }
            )
    check(len(matches) <= 1, "Ambiguous dated ownership", 409)
    if not matches and ended:
        return max(ended, key=lambda r: r["until"])
    return matches[0] if matches else None


def split_series(session, identity):
    """Version a separate, display-only split and bonus series against a dated identity."""
    check(session["basis"] == "TRADE" and session["day"] >= identity["since"],
          "Choose raw prices within the same listing", 409)
    events = sorted((r for r in identity["adjustments"] if session["day"] < r["ex_date"]),
                    key=lambda r: (r["ex_date"], r["id"]))
    factor = Fraction(1)
    for event in events:
        old, new = event["old_units"], event["new_units"]
        factor *= Fraction(old, new + old if event["action"] == "BONUS" else new)
    bars = [[ms, *(round(x * factor) for x in values), round(volume / factor)]
            for ms, *values, volume in session["bars"]]
    check(all(min(b[1:5]) > 0 and max(b[1:]) < 2**53 for b in bars),
          "Adjusted series outside display range", 409)
    data = dict(raw=session["id"], isin=identity["isin"], basis="SPLIT_BONUS_V1",
                references=[r["id"] for r in events], bars=bars, reference_only=True)
    return dict(data, id=digest(data))


def complete(session):
    bars = session["bars"]
    return bool(
        bars
        and session["through"] == session["end"]
        and not session["missing"]
        and len(bars) * 60000 == session["end"] - session["start"]
        and all(b[0] == session["start"] + i * 60000 for i, b in enumerate(bars))
    )


def prior_sessions(session, count=5, *, previous_week=False):
    """Require consecutive verified trading days, a stable source and no disputed revision."""
    venue = session["venue"]
    day = date.fromisoformat(session["day"])
    boundary = day - timedelta(days=day.weekday() + 7)
    result = []
    # Weekly OHLC stops at the previous Monday even when the week has fewer
    # than five sessions. Only participation needs a fixed observation count.
    while (day > boundary if previous_week else len(result) < count):
        if previous_week:
            day -= timedelta(days=1)
            schedule = calendar.schedule(venue, day)
            if schedule is None:
                return []
            if schedule.closed:
                continue
        else:
            day = calendar.previous_session(venue, day)
            if not day:
                return []
            schedule = calendar.schedule(venue, day)
            if schedule is None or schedule.closed:
                return []
        keys = db.rows(
            """SELECT h.id FROM market_hours h LEFT JOIN cash_revision r USING(id)
            WHERE venue=? AND symbol=? AND provider=? AND coalesce(r.blocked,0)=0
            AND day=? AND basis='TRADE' AND missing=0
            AND json_extract(payload,'$.through')=json_extract(payload,'$.end') LIMIT 2""",
            (venue, session["symbol"], session["provider"], day.isoformat()),
        )
        if len(keys) != 1:
            return []
        prior = history.read(keys[0]["id"], inspection=True)
        if (
            prior.get("quarantined")
            or not complete(prior)
            or calendar.schedule_segments(schedule, day) != [[prior["start"], prior["end"]]]
            or any(
                session[k] != prior[k] for k in ("symbol", "venue", "provider", "basis", "source", "scale")
            )
        ):
            return []
        if prior["day"] != day.isoformat() or prior["end"] > session["start"]:
            return []
        result.append(prior)
    return result


def broker_history(session, *, previous_week=False):
    if session["provider"] not in ("KITE_" + session["venue"], "UPSTOX") or session["basis"] != "TRADE":
        return None, []
    identity = issuer_at(session["venue"], session["symbol"], session["day"], session["start"], archival=True)
    if not identity or (
        session["provider"] == "UPSTOX" and session["source"] != session["venue"] + "_EQ|" + identity["isin"]
    ):
        return None, []
    prior = prior_sessions(session, previous_week=previous_week)
    if (
        not prior
        or identity["since"] > prior[-1]["day"]
        or any(prior[-1]["day"] < ex for ex, _ in identity["actions"])
    ):
        return identity, []
    return identity, prior


def participation(session):
    identity, prior = broker_history(session)
    if not prior or not identity["sector"]:
        return None
    keys = db.rows(
        """SELECT id FROM market_hours WHERE venue=? AND day=? AND basis='INDEX'
                    AND provider=? LIMIT 101""",
        (session["venue"], session["day"], session["provider"]),
    )
    if len(keys) > 100:
        return None
    candidates = []
    for item in keys:
        index = history.read(item["id"], inspection=True)
        source = index["source"]
        if (
            isinstance(source, dict)
            and source.get("sector") == identity["sector"]
            and source.get("index") in identity["indices"]
            and not index.get("quarantined")
            and index["start"] == session["start"]
            and index["end"] == session["end"]
            and complete(index)
            and index["venue"] == session["venue"]
            and index["provider"] == session["provider"]
            and index["basis"] == "INDEX"
        ):
            candidates.append(index)
    if len(candidates) != 1:
        return None
    index = candidates[0]
    sector = {b[0] - session["start"]: b[4] for b in index["bars"]}
    # Compare the same IST minute even on days with a special opening time.
    day = date.fromisoformat(session["day"])
    volumes = []
    for p in prior:
        shift = (day - date.fromisoformat(p["day"])).days * 86400000
        volumes.append({b[0] + shift - session["start"]: b[5] for b in p["bars"]})
    return index["source"]["index"], sector, volumes


def warmup(session):
    _, prior = broker_history(session, previous_week=True)
    day = date.fromisoformat(session["day"])
    monday = day - timedelta(days=day.weekday())
    week = [p for p in reversed(prior) if date.fromisoformat(p["day"]) < monday]
    if not week:
        return None, {}

    def ohlc(bars):
        return bars[0][1], max(b[2] for b in bars), min(b[3] for b in bars), bars[-1][4]

    return prior[0], {"day": ohlc(prior[0]["bars"]), "week": ohlc([b for p in week for b in p["bars"]])}
