"""Point-in-time weekly calendars for MT5 monitoring beyond the frozen backtest."""
from datetime import UTC, date, datetime
import json
import logging
from math import ceil
from threading import Lock
from time import monotonic
from uuid import uuid4

import httpx

from scripts.midnight_calendar_normalize import CURRENCIES, DAY, NY, midnight, parse, scope, stamp, sunday, weekly_facts
from . import midnight_calendar as calendars
from .config import STORAGE_ROOT

URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
EXTENSION = calendars.BUNDLED / "ff-restored.json"
CACHE = STORAGE_ROOT / "midnight-weekly"
_lock = Lock()
_retry_after = {}
log = logging.getLogger(__name__)


def empty_document():
    return dict(schema=1, taxonomy="Forex Factory weekly High, USD/GBP/AUD and All, observed",
                sources=[], coverage=[], events=[])


def append_snapshot(doc, raw, day, published):
    """A full vendor replacement becomes usable only once we have received it."""
    rows = parse(raw, "json")
    week = scope(rows)
    if week != sunday(day) or sunday(datetime.fromtimestamp(published, NY).date()) != week:
        raise ValueError("Weekly export is outside its observation week")
    if any(s["published"] >= published for s in doc["sources"]):
        raise ValueError("Out-of-order calendar observation")
    if not all(isinstance(v, str) and v.strip() for row in rows for v in row[:3]):
        raise ValueError("Incomplete weekly calendar fields")
    current, uncertain = weekly_facts(rows, week)
    previous = {e["id"]: e for e in doc["events"]}
    src = f"live-{published}"
    doc["sources"].append(dict(id=src, url=URL, week=str(week), sha256=calendars.sha(raw),
                               timezone="America/New_York", published=published,
                               retrieved_utc=datetime.fromtimestamp(published, UTC).isoformat()))
    for ident in sorted(set(current) | set(previous)):
        old = previous.get(ident)
        if ident not in current and old["status"] == "cancelled":
            continue
        event = current.get(ident) or old
        doc["events"].append(dict(event, status="scheduled" if ident in current else "cancelled",
                                  published=published, source=src))
    for i in range(7):
        d = week + i * DAY
        for currency in CURRENCIES:
            doc["coverage"].append(dict(id=f"{d}-{currency}", currency=currency,
                                        start=stamp(max(midnight(d), midnight(week, NY))),
                                        end=stamp(midnight(d + DAY)), complete=(currency, d) not in uncertain,
                                        published=published, source=src))


MAX_CALENDAR_BYTES = 1_000_000


def _fetch():
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=5) as client:
        with client.stream(
            "GET",
            URL,
            headers={"User-Agent": "TradeForge calendar monitor", "Accept-Encoding": "identity"},
        ) as response:
            response.raise_for_status()
            encodings = [v.strip().lower() for v in response.headers.get_list("content-encoding") if v.strip()]
            if any(enc != "identity" for enc in encodings):
                raise ValueError("Unsupported calendar content encoding")
            lengths = response.headers.get_list("content-length")
            if len(lengths) > 1:
                raise ValueError("Invalid calendar Content-Length header")
            if len(lengths) == 1:
                raw_length = lengths[0].strip()
                if not raw_length.isascii() or not raw_length.isdigit():
                    raise ValueError("Invalid calendar Content-Length header")
                if int(raw_length) > MAX_CALENDAR_BYTES:
                    raise ValueError("Oversized calendar response")
            data = bytearray()
            for chunk in response.iter_raw():
                if len(data) + len(chunk) > MAX_CALENDAR_BYTES:
                    raise ValueError("Oversized calendar response")
                data.extend(chunk)
            return bytes(data)


def _refresh(path, doc, day):
    if monotonic() < _retry_after.get(path, 0):
        return
    _retry_after[path] = monotonic() + 300
    raw = _fetch()
    now = ceil(datetime.now(UTC).timestamp())
    if doc["sources"] and doc["sources"][-1]["sha256"] == calendars.sha(raw):
        _retry_after[path] = monotonic() + 3600
        return
    append_snapshot(doc, raw, day, now)
    data = calendars.canonical(doc)
    calendars.Calendar(doc, calendars.sha(data))
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f".{uuid4().hex}.tmp")
    temp.write_bytes(data)
    temp.replace(path)
    _retry_after[path] = monotonic() + 3600


def calendar_for_day(day, base, *, refresh=True):
    """Preserve absent/custom pins and never extend the original historical population."""
    if base is None or day < date(2026, 12, 1):
        return base
    if base.digest != calendars.load_calendar(EXTENSION).digest:
        return base
    week = sunday(day)
    path = CACHE / f"{week}.json"
    with _lock:
        if path.exists():
            doc = json.loads(path.read_bytes())
            if not doc["sources"] or any(s["week"] != str(week) for s in doc["sources"]):
                raise ValueError("Calendar cache week mismatch")
        elif not refresh or day != datetime.now(NY).date():
            return base
        else:
            doc = _seed(week)
        if refresh and day == datetime.now(NY).date():
            try:
                _refresh(path, doc, day)
            except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
                log.warning("Midnight weekly calendar refresh failed: %s", exc)
                doc = json.loads(path.read_bytes()) if path.exists() else _seed(week)
        return calendars._parse_calendar(calendars.canonical(doc))


def _seed(week):
    doc = json.loads(EXTENSION.read_bytes())
    doc["sources"] = [s for s in doc["sources"] if s.get("week") == str(week)]
    ids = {s["id"] for s in doc["sources"]}
    if not ids:
        return empty_document()
    for key in ("coverage", "events"):
        doc[key] = [row for row in doc[key] if row["source"] in ids]
    return doc
