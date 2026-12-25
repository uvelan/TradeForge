"""Build an as-of calendar from hash-verified, whole Forex Factory weekly exports."""
import argparse
import base64
import csv
import gzip
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import UTC, datetime, time, timedelta
from hashlib import sha1, sha256
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
CURRENCIES = ("AUD", "GBP", "USD")
IMPACTS = {"High", "Medium", "Low", "Holiday", "None", "Non-Economic"}
DAY = timedelta(days=1)


def stamp(dt):
    return int(dt.timestamp())


def midnight(date, zone=UTC):
    return datetime.combine(date, time(), zone)


def sunday(date):
    return date - timedelta(days=(date.weekday() + 1) % 7)


def xml_csv_row(country, title, impact, date, clock):
    day = datetime.strptime(date.strip(), "%m-%d-%Y").date()
    unknown = clock.lower().strip() in {"all day", "tentative", ""}
    dt = midnight(day) if unknown else datetime.strptime(date + " " + clock.strip(), "%m-%d-%Y %I:%M%p").replace(tzinfo=UTC)
    return country, title, impact, dt, unknown


def read_ical(raw):
    text = re.sub(r"\r?\n[ \t]", "", raw.decode("utf-8-sig"))
    if not text.rstrip().endswith("END:VCALENDAR"):
        raise ValueError("Unterminated calendar")
    blocks = re.findall(r"BEGIN:VEVENT\r?\n(.*?)END:VEVENT", text, re.S)
    if len(blocks) != text.count("BEGIN:VEVENT"):
        raise ValueError("Unterminated event")
    for block in blocks:
        fields = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
        summary = re.fullmatch(r"[^A-Za-z0-9]*([A-Z]{2,3}) (.+)", fields["SUMMARY"])
        if not summary:
            raise ValueError("Unrecognized iCalendar summary")
        country, title = summary.groups()
        country = {"AU": "AUD", "UK": "GBP", "US": "USD", "WW": "All"}.get(country, country)
        title = re.sub(r"\\([;,\\])", r"\1", title)
        impact = re.search(r"Impact: ([A-Za-z-]+)", fields["DESCRIPTION"]).group(1)
        key = next(k for k in fields if k.startswith("DTSTART"))
        val = fields[key]
        if key == "DTSTART;VALUE=DATE":
            dt = datetime.strptime(val, "%Y%m%d").replace(tzinfo=NY)
        elif val.endswith("Z"):
            dt = datetime.strptime(val, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        elif key == "DTSTART;TZID=America/New_York":
            dt = datetime.strptime(val, "%Y%m%dT%H%M%S").replace(tzinfo=NY)
        else:
            raise ValueError("Unknown iCalendar timezone")
        yield country, title, impact, dt.astimezone(UTC), "VALUE=DATE" in key


def parse(raw, fmt):
    if raw.startswith(b"\x1f\x8b"):
        raw = gzip.decompress(raw)
    if fmt == "ics":
        return list(read_ical(raw))
    if fmt == "json":
        rows = []
        for row in json.loads(raw):
            dt = datetime.fromisoformat(row["date"])
            if dt.tzinfo is None or dt.utcoffset() != dt.astimezone(NY).utcoffset():
                raise ValueError("Unverified JSON timezone")
            rows.append((row["country"], row["title"], row["impact"], dt.astimezone(UTC), False))
        return rows
    if fmt == "xml":
        root = ET.fromstring(raw)
        if root.tag != "weeklyevents" or any(node.tag != "event" for node in root):
            raise ValueError("Unexpected XML weekly document")
        return [xml_csv_row(*(node.findtext(k) for k in ("country", "title", "impact", "date", "time"))) for node in root]
    reader = csv.DictReader(raw.decode("utf-8-sig").splitlines())
    # The original weekly CSV had seven columns before the per-event URL was added.
    fields = ["Title", "Country", "Date", "Time", "Impact", "Forecast", "Previous"]
    if fmt != "csv" or reader.fieldnames not in (fields, fields + ["URL"]):
        raise ValueError("CSV fields differ")
    rows = []
    for row in reader:
        if None in row or None in row.values() or ("URL" in row and not row["URL"].startswith("https://www.forexfactory.com/calendar/")):
            raise ValueError("Incomplete CSV event")
        rows.append(xml_csv_row(*(row[k] for k in ("Country", "Title", "Impact", "Date", "Time"))))
    return rows


def scope(rows):
    # Both rendered UTC and NY representations refer to the same nominal week.
    # Only certify their intersection when week-start timezone is ambiguous.
    if not rows or any(not country or not title.strip() for country, title, _, _, _ in rows):
        raise ValueError("Missing country, title or entire weekly population")
    dates = [dt.date() for _, _, _, dt, _ in rows]
    votes = Counter(sunday(d) for d in dates)
    week = votes.most_common(1)[0][0]
    if len(set(dates)) < 3 or len({r[0] for r in rows}) < 4:
        raise ValueError("Cannot establish unfiltered weekly population")
    if any(not (week <= d <= week + 7 * DAY) for d in dates):
        raise ValueError("Rows cross ambiguous weekly scopes")
    if any(r[2] not in IMPACTS for r in rows):
        raise ValueError("Unknown impact label")
    return week


def digest_id(key):
    return sha256(json.dumps(key, ensure_ascii=True).encode()).hexdigest()[:24]


def weekly_facts(rows, week):
    by_title = defaultdict(list)
    uncertain = set()
    for country, title, impact, dt, untimed in rows:
        if impact != "High":
            continue
        currencies = CURRENCIES if country == "All" else [country] if country in CURRENCIES else []
        for c in currencies:
            # The feeds sometimes encode unknown times as UTC midnight.
            if untimed or dt.time() == time():
                uncertain.add((c, dt.date()))
                continue
            by_title[(c, " ".join(title.split()).casefold())].append((dt, title))
    current = {}
    for (currency, normalized), entries in sorted(by_title.items()):
        for n, (dt, title) in enumerate(sorted(entries)):
            ident = digest_id((str(week), currency, normalized, n))
            current[ident] = dict(id=ident, currency=currency, title=title, at=stamp(dt), impact="high")
    return current, uncertain


def normalize(cache, acquisition, output, audit):
    source_rows = json.loads(acquisition.read_bytes())
    sources, certificates, events, audit_rows = [], [], [], []
    last_events, last_complete = defaultdict(dict), {}
    seen = set()
    # A newer indexed version may contain an amendment even if replay is down.
    # Once the relevant week is over its past decisions cannot be changed.
    latest_cert = {}
    def suspend(record, reason):
        capture = datetime.strptime(record["captured"], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        published = stamp(capture)
        affected = [r for r in latest_cert.values() if r["end"] > published and r["complete"]]
        if not affected:
            return
        identity = {key:record[key] for key in ("captured","url","cdx_digest","format")}
        index_bytes = json.dumps(identity,sort_keys=True,separators=(",",":")).encode()
        source = "cdx-gap-" + record["captured"] + "-" + record["format"]
        sources.append(dict(id=source, url=record["archive"], original=record["url"], published=published,
                            timezone="UTC", retrieved_utc=record["retrieved_utc"], sha256=sha256(index_bytes).hexdigest(),
                            hash_basis="canonical CDX metadata only", cdx_digest=record["cdx_digest"], reason=reason))
        for old in affected:
            if old["published"] == published:
                old.update(source=source, complete=False)
            else:
                new = dict(old, published=published, source=source, complete=False)
                certificates.append(new)
                latest_cert[old["id"]] = new
            last_complete[old["id"]] = False

    # Multiple formats can be indexed at the same second. Apply gaps last
    # so an unreadable revision always wins for clearance, in either order.
    pending_gap = None
    for record in sorted(source_rows, key=lambda r: (r["captured"], ["xml", "csv", "json", "ics", "html"].index(r["format"]), r["url"])):
        if pending_gap and pending_gap[0]["captured"] != record["captured"]:
            suspend(*pending_gap)
            pending_gap = None
        if "sha256" not in record:
            pending_gap = (record, "An indexed weekly revision could not be verified")
            audit_rows.append(dict(captured=record["captured"], rejected="Original response unavailable or digest mismatch"))
            continue
        raw = (cache / record["file"]).read_bytes()
        if (sha256(raw).hexdigest() != record["sha256"] or
                base64.b32encode(sha1(raw).digest()).decode() != record["cdx_digest"]):
            raise ValueError("Source digest mismatch: " + record["file"])
        zone = "America/New_York" if record["format"] in {"ics", "json"} else "UTC"
        try:
            if record["format"] == "html":
                from scripts.midnight_calendar_pages import parse_page
                week, rows, zone = parse_page(raw, record)
                if scope(rows) != week:
                    raise ValueError("Weekly page dates do not match its events")
            else:
                rows = parse(raw, record["format"])
                week = scope(rows)
        except (ValueError, KeyError, IndexError, ET.ParseError, AttributeError, TypeError, StopIteration) as exc:
            pending_gap = (record, "An archived weekly population could not be certified")
            audit_rows.append(dict(file=record["file"], rejected=str(exc)))
            continue
        capture = datetime.strptime(record["captured"], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        pub = stamp(capture)
        if (week, pub) in seen:
            audit_rows.append(dict(file=record["file"], superseded="same-second format priority"))
            continue
        seen.add((week, pub))
        src = "ff-" + record["captured"] + "-" + record["format"]
        sources.append(dict(id=src, url=record["archive"], original=record["url"], sha256=record["sha256"],
                            retrieved_utc=record["retrieved_utc"], timezone=zone, published=pub,
                            week=str(week), cdx_digest=record["cdx_digest"],
                            **{k:record[k] for k in ("attestation","witness") if k in record}))
        current, uncertain = weekly_facts(rows, week)
        previous = last_events[week]
        for ident in sorted(set(previous) | set(current)):
            if previous.get(ident) == current.get(ident):
                continue
            values = current.get(ident) or previous[ident]
            events.append(dict(**values, status="scheduled" if ident in current else "cancelled", source=src, published=pub))
        last_events[week] = current
        for i in range(7):
            day = week + i * DAY
            start = max(midnight(day), midnight(week, NY))
            end = midnight(day + DAY)
            for currency in CURRENCIES:
                ident = f"{day}-{currency}"
                complete = (currency, day) not in uncertain
                if last_complete.get(ident) == complete:
                    continue
                last_complete[ident] = complete
                certificates.append(dict(id=ident, currency=currency, start=stamp(start), end=stamp(end),
                                         published=pub, source=src, complete=complete))
                latest_cert[ident] = certificates[-1]
        audit_rows.append(dict(file=record["file"], week=str(week), population=len(rows), high_timed=len(current),
                               unknown_days=sorted(f"{d}:{c}" for c, d in uncertain)))
    if pending_gap:
        suspend(*pending_gap)
    doc = dict(schema=1, taxonomy="Forex Factory weekly High, USD/GBP/AUD and All, archive as-of v2",
               sources=sources, coverage=certificates, events=events)
    for file, obj in ((output, doc), (audit, audit_rows)):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes((json.dumps(obj, sort_keys=True, indent=2) + "\n").encode())
    print(f"{sum('week' in s for s in sources)} qualifying captures, {len(last_events)} distinct weeks, {len(events)} high event revisions")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("cache", "acquisition", "output", "audit"):
        parser.add_argument(arg, type=Path)
    normalize(**vars(parser.parse_args()))
