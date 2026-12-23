"""Point-in-time cash research headlines with independent issuer and macro limits."""

import json
from collections.abc import Iterable

from .. import db
from .contracts import IST, canonical

_DAY_MS = 86_400_000
_IST_MS = int(IST.utcoffset(None).total_seconds() * 1000)
_LIMIT = 5


def headlines(venue: str, symbols: Iterable[str], cutoff: int) -> dict[str, dict]:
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
