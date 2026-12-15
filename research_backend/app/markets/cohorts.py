"""Plan read-only M1 pages from dated listing and optional membership receipts."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import Field

from .contracts import IST, Input, check, digest, canonical
from . import sources, tape
from .. import db

DAY = timedelta(days=1)


class Cohort(Input):
    venue: Literal["NSE", "BSE"]
    start: str
    end: str
    registry_id: str = Field(pattern="^[a-f0-9]{64}$")
    membership_id: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")


def windows(intervals, first, stop):
    merged = []
    for a, b, _ in sorted(intervals, key=lambda row: row[0]):
        left = max(date.fromisoformat(a), first)
        right = min(date.fromisoformat(b) if b else stop, stop)
        if right <= left:
            continue
        if merged and left <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(right, merged[-1][1]))
        else:
            merged.append((left, right))
    return merged


def plan(req):
    first, last = sources.span(req.start, req.end, 3660)
    check(first >= date(2022, 1, 1) and last < datetime.now(IST).date(),
          "Use completed cash dates from 2022 onwards")
    register = tape.saved(req.registry_id)
    check("listings" in register, "Choose a dated listing register", 409)
    listings = defaultdict(list)
    for row in register["listings"]:
        if row["venue"] == req.venue:
            listings[row["symbol"]].append(row)
    if req.membership_id:
        check(req.venue == "NSE", "NIFTY membership requires NSE")
        membership = tape.saved(req.membership_id)
        check("intervals" in membership, "Choose a membership receipt", 409)
        targets = membership["intervals"]
    else:
        targets = {s: [(r["start"], r["end"], None) for r in rows] for s, rows in listings.items()}

    pages = []
    missing = []
    for symbol in sorted(targets):
        identities = sorted(listings[symbol], key=lambda item: item["start"])
        for left, right in windows(targets[symbol], first, last + DAY):
            cursor = left
            for row in identities:
                a = max(left, date.fromisoformat(row["start"]))
                b = min(right, date.fromisoformat(row["end"]) if row["end"] else right)
                if a >= b:
                    continue
                if a > cursor:
                    missing.append((symbol, str(cursor), str(a - DAY)))
                cursor = b
                while a < b:
                    end = min(b, a + 27 * DAY)
                    pages.append(["india", dict(venue=req.venue, symbol=symbol, isin=row["isin"],
                                                 start=str(a), end=str(end - DAY), recover=False,
                                                 registry_id=req.registry_id)])
                    check(len(pages) <= 4000, "Split the date range into smaller downloads")
                    a = end
            if cursor < right:
                missing.append((symbol, str(cursor), str(right - DAY)))
    check(not missing, f"Missing listing intervals ({len(missing)}). First gaps {missing[:5]}", 409)
    check(pages, "No listed instruments for these dates", 409)
    return pages


def enqueue(req):
    pages = plan(req)
    job = digest(["dated-cohort-v1", req.model_dump(), pages])
    with db.transaction() as conn:
        conn.execute("INSERT OR IGNORE INTO archive_cohort VALUES(?,?)",
                     (job, canonical(req.model_dump())))
        conn.executemany("INSERT OR IGNORE INTO archive_page(job,page,payload,status) VALUES(?,?,?,'QUEUED')",
                         ((job, i, canonical(page)) for i, page in enumerate(pages)))
    return job, len({page[1]["symbol"] for page in pages})
