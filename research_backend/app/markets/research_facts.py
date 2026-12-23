"""Point-in-time issuer filings, financial evidence and scoped cash research headlines."""

import json
import re
from collections.abc import Iterable, Sequence
from datetime import datetime

from .. import db
from . import company_history, intelligence, providers
from .contracts import IST, canonical, check, timestamp

_DAY_MS = 86_400_000
_IST_MS = int(IST.utcoffset(None).total_seconds() * 1000)
_LIMIT = 5


def headlines(venue: str, symbols: Iterable[str], cutoff: int, *, listings=None) -> dict[str, dict]:
    """Return the newest five unique, received headlines per scope in the last 24h.

    Omitted counts include only distinct eligible stories beyond the display limit.
    Keep the SQL native on both stores by inspecting the payload after filtering.
    """
    scopes = sorted(set(symbols) | {"*"})
    result = {symbol: {"items": [], "omitted": 0} for symbol in scopes}
    marks = ",".join("?" for _ in scopes)
    query = f"""
        SELECT symbol, id, known, payload FROM desk_fact
        WHERE venue=? AND symbol IN ({marks})
          AND kind IN ('NEWS', 'MACRO', 'EARNINGS', 'EVENT')
          AND known BETWEEN ? AND ? AND received<=?
        ORDER BY symbol, known DESC, received DESC, id DESC
    """
    previous = None
    seen = set()
    with db.transaction() as conn:
        for row in conn.execute(query, (venue, *scopes, cutoff - _DAY_MS, cutoff, cutoff)):
            if listings is not None and row["symbol"] != "*":
                start = listings.get(row["symbol"])
                published = datetime.fromtimestamp(row["known"] // 1000, IST).date().isoformat()
                if not start or published < start:
                    continue
            fact = json.loads(row["payload"])
            if fact.get("archival"):
                continue
            symbol = row["symbol"]
            if symbol != previous:
                previous = symbol
                seen.clear()
            # As in intelligence.enrich, a different occurrence or revised value
            # is distinct even when the headline and IST publication day match.
            key = (
                fact["title"].strip().casefold(),
                (row["known"] + _IST_MS) // _DAY_MS,
                fact.get("occurs"),
                canonical(fact.get("values")),
            )
            if key in seen:
                continue
            seen.add(key)
            scope = result[symbol]
            if len(scope["items"]) == _LIMIT:
                scope["omitted"] += 1
            else:
                scope["items"].append({
                    "id": row["id"],
                    "title": fact["title"],
                    "published": fact["published"],
                    "source": fact["source"],
                })
    return result

_FISCAL_FIELDS = ("period", "frequency", "scope", "currency", "unit")
_MAX_PEERS = 12


def _ratios(filing, sector):
    values = filing["values"] if filing else {}

    def ratio(numerator, denominator, scale=1, unsuitable=None):
        reason = None
        if not filing:
            reason = "No filing received by cutoff."
        elif unsuitable:
            reason = unsuitable
        elif numerator is None or values.get(denominator) is None:
            reason = "Missing statement inputs."
        elif values[denominator] <= 0:
            reason = f"{denominator.upper()} must be positive."
        value = None if reason else intelligence.ratio(numerator, values[denominator], scale)
        return {"value": value, "reason": reason}

    leverage = None
    if not sector:
        leverage = "Missing sector for leverage comparison."
    elif re.search(r"bank|financ|insurance|nbfc|lending|credit institution", sector, re.I):
        leverage = "Industrial leverage is unsuitable for financial issuers."
    annual = None if filing and filing["frequency"] == "ANNUAL" else "Annual EBITDA required."
    debt, cash = values.get("debt"), values.get("cash")
    net = debt - cash if debt is not None and cash is not None else None
    return {
        "net_margin_pct": ratio(values.get("net_income"), "revenue", 100),
        "debt_to_equity": ratio(debt, "equity", unsuitable=leverage),
        "net_debt_to_ebitda": ratio(net, "ebitda", unsuitable=leverage or annual),
    }


def _adverse_effects(values):
    effects = []
    if (values.get("net_income") or 0) < 0:
        effects.append("A reported net loss reduces retained earnings.")
    if (values.get("operating_cash_flow") or 0) < 0:
        effects.append("Operations consumed cash, increasing funding needs.")
    if values.get("equity") is not None and values["equity"] <= 0:
        effects.append("Non-positive book equity leaves no reported equity cushion.")
    return effects


def _fiscal_key(filing):
    return tuple(filing[k] for k in _FISCAL_FIELDS)


def _snapshot(conn, issuer, cutoff, day, target=None):
    versions = company_history._load(conn, issuer, cutoff)
    active = [r for r in company_history._heads(versions).values() if company_history._project(r, day)["active"]]
    sector = next((r for r in active if r["kind"] == "SECTOR"), None)
    filings = [r for r in active if r["kind"] == "FILING"]
    if target:
        filings = [f for f in filings if _fiscal_key(f) == _fiscal_key(target)]
    latest = max(filings, key=lambda f: (f["period"], f["scope"] == "CONSOLIDATED",
                                        f["frequency"] == "ANNUAL"), default=None)
    return versions, sector, latest


def _expectation(conn, versions, filing):
    if not filing:
        return {"source": None, "reason": "No filing received by cutoff."}
    # A correction never moves the deadline for obtaining an independent estimate.
    original = next(v for v in versions if v["key"] == filing["key"])
    release = timestamp(original["published"])
    day = datetime.fromtimestamp(release // 1000, IST).date().isoformat()
    listings = [r for r in company_history._heads(versions).values()
                if r["kind"] == "LISTING" and r["start"] <= day < company_history._end(r)]
    if not listings or len(listings) > 12:
        return {"source": None, "reason": "Missing or excessive release-date listings."}
    candidates = []
    for listing in listings:
        rows = conn.execute("""
            SELECT id, payload, known, received FROM desk_fact
            WHERE venue=? AND symbol=? AND kind='CONSENSUS' AND known<? AND received<?
            ORDER BY known DESC, received DESC, id DESC LIMIT 65
        """, (listing["venue"], listing["symbol"], release, release)).fetchall()
        for index, row in enumerate(rows):
            if index == 64:
                return {"source": None, "reason": "Consensus history exceeds the review limit."}
            estimate = json.loads(row["payload"])
            fields = ("period", "frequency", "scope", "currency")
            if estimate.get("archival") or any(estimate.get(k) != filing[k] for k in fields):
                continue
            if estimate.get("values", {}).get("eps") is None or not estimate.get("source"):
                continue
            known_day = datetime.fromtimestamp(row["known"] // 1000, IST).date().isoformat()
            if (known_day < listing["start"] or timestamp(estimate["occurs"]) != release
                    or timestamp(estimate["published"]) != row["known"] or row["known"] > row["received"]):
                continue
            candidates.append(dict(id=row["id"], published=estimate["published"], source=estimate["source"],
                                   known=row["known"], received_ms=row["received"], release_ms=release,
                                   venue=listing["venue"], symbol=listing["symbol"], reason=None))
            break
    if not candidates:
        return {"source": None, "reason": "No matching pre-release consensus received."}
    return max(candidates, key=lambda c: (c["known"], c["received_ms"], c["id"]))


def fundamentals(issuer: str, cutoff: int, *, peers: Sequence[str] = ()) -> dict:
    """Latest effective filing at an inclusive UTC-ms cutoff. Prefer consolidated,
    then annual statements on period ties. Compare only explicitly supplied issuers.
    """
    check(type(cutoff) is int and 0 <= cutoff <= providers.now(), "Use a past or current cutoff")
    check(not isinstance(peers, str) and len(peers) <= _MAX_PEERS, "Provide at most 12 peer issuers")
    day = datetime.fromtimestamp(cutoff // 1000, IST).date().isoformat()
    comparisons = []
    with db.transaction() as conn:
        conn.execute("BEGIN")
        versions, sector_row, filing = _snapshot(conn, issuer, cutoff, day)
        sector = sector_row["sector"] if sector_row else None
        expectation = _expectation(conn, versions, filing)
        earlier = [r for r in company_history._heads(versions).values()
                   if filing and r["kind"] == "FILING" and r["period"] < filing["period"]
                   and _fiscal_key(r)[1:] == _fiscal_key(filing)[1:]]
        prior_filing = max(earlier, key=lambda r: r["period"], default=None)
        for peer in sorted(set(peers) - {issuer}):
            reason = None
            if not sector or not filing:
                reason = "Missing issuer sector or filing."
            else:
                _, other, statement = _snapshot(conn, peer, cutoff, day, filing)
                if not other or other["sector"].casefold() != sector.casefold():
                    reason = "Missing or different sector."
                elif not statement:
                    reason = "No matching fiscal period, frequency, scope and units."
            if reason:
                comparisons.append({"issuer_id": peer, "reason": reason})
            else:
                comparisons.append({"issuer_id": peer, "reason": None, "filing": statement,
                                    "sector_evidence": other, "ratios": _ratios(statement, sector)})
    return {
        "issuer_id": issuer, "cutoff_ms": cutoff, "day": day, "sector": sector,
        "sector_evidence": sector_row, "filing": filing, "prior_filing": prior_filing,
        "ratios": _ratios(filing, sector),
        "expectation": expectation, "adverse_effects": _adverse_effects(filing["values"] if filing else {}),
        "peers": comparisons, **company_history.RESEARCH,
    }
