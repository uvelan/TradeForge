"""Point-in-time schedule snapshots, coverage certificates and replay input pins."""
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from .midnight_versions import rules_digest

ROOT = Path(__file__).resolve().parents[2]
RULES_PATH = Path(__file__).with_name("midnight_rules.json")
QUOTE_MANIFEST = ROOT / "docs/midnight-fvg/manifest.json"
BUNDLED = ROOT / "docs/midnight-fvg/v2/calendars"
CURRENCIES = {"GBP", "AUD", "USD"}


def sha(data):
    return sha256(data).hexdigest()


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _nonempty(row, *keys):
    if any(not isinstance(row.get(k), str) or not row[k].strip() for k in keys):
        raise ValueError(f"Calendar requires text fields {keys}")


def _versions(rows, sources, kind):
    identities = defaultdict(dict)
    for row in rows:
        _nonempty(row, "id", "currency", "source")
        if row["source"] not in sources or row["currency"] not in CURRENCIES:
            raise ValueError("Unknown calendar currency or source")
        keys = ("published", "at") if kind == "event" else ("published", "start", "end")
        if any(type(row.get(k)) is not int or row[k] < 0 for k in keys):
            raise ValueError(f"Calendar {kind} requires UTC epoch seconds")
        source = sources[row["source"]]
        captured = source.get("published")
        retrieved = datetime.fromisoformat(source["retrieved_utc"].replace("Z", "+00:00")).timestamp()
        if row["published"] > retrieved or (captured is not None and row["published"] < captured):
            raise ValueError("Calendar revision conflicts with source chronology")
        if kind == "event":
            _nonempty(row, "title")
            if row.get("impact") not in ("high", "other") or row.get("status") not in ("scheduled", "cancelled"):
                raise ValueError("Invalid calendar event status or impact")
        elif row["end"] <= row["start"] or type(row.get("complete")) is not bool:
            raise ValueError("Invalid calendar coverage certificate")
        versions = identities[(row["currency"], row["id"])]
        if row["published"] in versions:
            raise ValueError("Conflicting calendar versions at one publication time")
        versions[row["published"]] = row
    return [(sorted(versions), versions) for versions in identities.values()]


class VersionIndex:
    """Find identities that ever intersected a day, then select their as-of revision."""
    def __init__(self, rows, sources, kind):
        self.histories = _versions(rows, sources, kind)
        self.days = defaultdict(set)
        self.wide = defaultdict(set)
        for idx, (_, versions) in enumerate(self.histories):
            for row in versions.values():
                first = row.get("at", row.get("start")) // 86400
                last = first if kind == "event" else (row["end"] - 1) // 86400
                if last - first > 45:
                    self.wide[row["currency"]].add(idx)
                else:
                    for day in range(first, last + 1):
                        self.days[row["currency"], day].add(idx)

    def positions(self, currencies, when, left, right):
        hits = set()
        for currency in currencies:
            hits.update(self.wide.get(currency, ()))
            for day in range(left // 86400, right // 86400 + 1):
                hits.update(self.days.get((currency, day), ()))
        for idx in hits:
            epochs, versions = self.histories[idx]
            i = bisect_right(epochs, when) - 1
            if i >= 0:
                yield epochs, versions, i


class Calendar:
    def __init__(self, document, digest):
        if document.get("schema") != 1:
            raise ValueError("Unknown calendar schema")
        _nonempty(document, "taxonomy")
        self.taxonomy = document["taxonomy"]
        self.digest = digest
        self.normalized_digest = sha(canonical(document))
        self.sources = {}
        for source in document["sources"]:
            _nonempty(source, "id", "url", "sha256", "retrieved_utc", "timezone")
            date = datetime.fromisoformat(source["retrieved_utc"].replace("Z", "+00:00"))
            if date.tzinfo is None or date.utcoffset() is None:
                raise ValueError("Retrieval time requires timezone")
            ZoneInfo(source["timezone"])
            if source["id"] in self.sources or len(source["sha256"])!=64 or any(c not in "0123456789abcdef" for c in source["sha256"]):
                raise ValueError("Invalid calendar source identity or SHA-256")
            self.sources[source["id"]] = source
        self.coverage = VersionIndex(document["coverage"], self.sources, "coverage")
        self.events = VersionIndex(document["events"], self.sources, "event")
        self.boundaries = lru_cache(maxsize=24)(self._boundaries)
        self.evidence = lru_cache(maxsize=4096)(self._evidence)

    def _boundaries(self, currencies, minutes):
        margin = minutes*60
        times = set()
        for versions in (self.coverage,self.events):
            for _, revisions in versions.histories:
                for published,r in revisions.items():
                    if r["currency"] not in currencies:
                        continue
                    times.add(published)
                    if "at" in r:
                        times.update((r["at"]-margin, r["at"]+margin+1))
                    else:
                        times.update((r["start"]-margin, r["start"]+margin, r["end"]-margin, r["end"]+margin))
        return tuple(sorted(times))

    def _evidence(self, currencies, when, minutes):
        left,right = when-minutes*60, when+minutes*60
        groups = defaultdict(list)
        uncertain = []
        for epochs, versions, i in self.coverage.positions(currencies, when, left, right):
            row = versions[epochs[i]]
            if row["start"] <= right and row["end"] > left:
                if row["complete"]:
                    groups[row["currency"]].append(row)
                else:
                    uncertain.append(row)
        covered, certificates = [], []
        for currency in currencies:
            # Half-open certificates may adjoin. Every second of the inclusive
            # news window, including its right endpoint, needs corroboration.
            frontier = left
            for row in sorted(groups[currency],key=lambda r:(r["start"],r["end"],r["id"])):
                if row["start"]>frontier:
                    break
                if row["end"]>frontier:
                    certificates.append(row)
                    frontier=row["end"]
                    if frontier>right:
                        covered.append(currency)
                        break
        events, superseded = [], []
        def blocks(e):
            return e["status"] == "scheduled" and e["impact"] == "high" and left <= e["at"] <= right
        for epochs, versions, i in self.events.positions(currencies, when, left, right):
            latest = versions[epochs[i]]
            if blocks(latest):
                events.append(latest)
            elif any(blocks(versions[t]) for t in epochs[:i]):
                superseded.append(latest)
        def sort_key(e):
            return (e["at"], e["currency"], e["id"])
        events.sort(key=sort_key)
        superseded.sort(key=sort_key)
        uncertain.sort(key=lambda r:(r["start"],r["currency"],r["id"]))
        missing=sorted(set(currencies)-set(covered))
        status="NEWS_BLACKOUT" if events else "UNKNOWN_CALENDAR" if missing else "PASS"
        source_ids=sorted({r["source"] for r in certificates+events+uncertain+superseded})
        return dict(as_of=when,status=status,window=[left,right],covered=covered,missing=missing,
                    reason={"PASS":"All required currencies have cutoff-visible full-population coverage",
                            "NEWS_BLACKOUT":"Known high-impact event inside the inclusive window",
                            "UNKNOWN_CALENDAR":"Incomplete cutoff-visible coverage of the required high-impact population"}[status],
                    taxonomy=self.taxonomy,calendar_sha256=self.digest,coverage=certificates,uncertain=uncertain,events=events,superseded=superseded,
                    sources=[self.sources[i] for i in source_ids])

    def changes(self, currencies, start, end, minutes):
        """Boundaries strictly after start through end, in UTC seconds."""
        ts=self.boundaries(tuple(currencies),minutes)
        return ts[bisect_right(ts,start):bisect_right(ts,end)]


def load_calendar(path):
    if path is None:
        return None
    return _parse_calendar(Path(path).read_bytes())


@lru_cache(maxsize=3)
def _parse_calendar(raw):
    try:
        return Calendar(json.loads(raw),sha(raw))
    except (KeyError, TypeError, AttributeError, OverflowError) as error:
        raise ValueError(f"Invalid calendar document: {error}") from error


def pinned_calendar(directory, expected_sha):
    """Select the archived bytes authenticated by the saved strategy version."""
    if not isinstance(expected_sha, str) or len(expected_sha) != 64 or any(c not in "0123456789abcdef" for c in expected_sha):
        raise ValueError("Invalid saved calendar SHA-256")
    for path in sorted(Path(directory).glob("*.json")):
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if sha(raw) == expected_sha:
            try:
                return _parse_calendar(raw)
            except ValueError as error:
                raise ValueError(f"Pinned calendar {expected_sha} is invalid: {error}") from error
    raise ValueError(f"Pinned calendar {expected_sha} is unavailable or has changed")


def evidence(calendar, currencies, when, minutes=30):
    if calendar is not None:
        return calendar.evidence(tuple(currencies),when,minutes)
    return dict(as_of=when,status="UNKNOWN_CALENDAR",window=[when-minutes*60,when+minutes*60],
                reason="No pinned historical calendar",covered=[],missing=list(currencies),coverage=[],
                events=[],superseded=[],uncertain=[],sources=[],calendar_sha256=None,taxonomy=None)


def annotate_gates(case, calendar, minutes):
    currencies = (case["symbol"][:3], case["symbol"][3:])
    for event in case["events"]:
        if event.get("reason") in ("NEWS_BLACKOUT", "UNKNOWN_CALENDAR"):
            at_scan = event["state"] == "rejected" and "decision" not in case
            if case["variant"] in ("sequential", "external", "context", "normalized"):
                at_scan = event["at"] == case["arm"] and "sweep_close_checked" not in case
            cutoff = case.get("calendar_check", case["arm"]-180 if at_scan else event["at"])
            event["calendar_as_of"] = cutoff
            event["calendar_evidence"] = evidence(calendar, currencies, cutoff, minutes)


def inputs(quote_hash, rules_hash, calendar, *, rollover=False):
    pins=dict(version=2,quote_manifest_sha256=quote_hash,rules_sha256=rules_hash,
              calendar_sha256=calendar.digest if calendar else None,
              normalized_sha256=calendar.normalized_digest if calendar else None)
    if rollover:
        pins.update(version=3, previous_fx_day="ny-1700-first-five-observed")
    return {"id":sha(canonical(pins)),**pins}


def registered_runs(directory, quote_manifest=None, *, skip_invalid=False, rollover=False, variant="strict", legacy=False):
    quote_hash=sha(Path(quote_manifest or QUOTE_MANIFEST).read_bytes())
    rules_hash=rules_digest(RULES_PATH, variant, legacy=legacy)
    yield inputs(quote_hash,rules_hash,None,rollover=rollover),None
    for path in sorted(Path(directory).glob('*.json')):
        try:
            calendar=load_calendar(path)
        except (ValueError, OSError):
            if skip_invalid:
                continue
            raise
        yield inputs(quote_hash,rules_hash,calendar,rollover=rollover),calendar


def resolve_run(run_id,directory,quote_manifest=None):
    """Only server-configured manifests may be selected by HTTP callers."""
    if run_id is None:
        return None,None
    if len(run_id)!=64 or any(c not in "0123456789abcdef" for c in run_id):
        raise ValueError("Invalid Midnight run digest")
    for rollover, variant in ((False, "strict"), (True, "strict"), (True, "sequential"), (True, "external"), (True, "context")):
        for pin, calendar in registered_runs(directory, quote_manifest, skip_invalid=True,
                                            rollover=rollover, variant=variant):
            if pin["id"] == run_id:
                return pin, calendar
    for pin, calendar in registered_runs(directory, quote_manifest, skip_invalid=True,
                                         rollover=True, variant="external", legacy=True):
        if pin["id"] == run_id:
            return pin, calendar
    raise ValueError("Pinned run inputs are unavailable or have changed")


def calendar_segments(calendar,currencies,start,end,minutes):
    edges=[start,*((calendar.changes(currencies,start,end-1,minutes)) if calendar else ()),end]
    results=[]
    for a,b in zip(edges,edges[1:]):
        ev=evidence(calendar,currencies,a,minutes)
        signature=(ev["status"],tuple(ev["covered"]),tuple((e["id"],e["published"]) for e in ev["events"]),
                   tuple((r["id"],r["published"]) for r in ev["coverage"]+ev["uncertain"]+ev["superseded"]))
        if results and results[-1][0]==signature:
            results[-1][1]["end"]=b
        else:
            results.append((signature,dict(start=a,end=b,status=ev["status"],covered=ev["covered"],missing=ev["missing"],
                            event_ids=[e["id"] for e in ev["events"]],sources=[s["id"] for s in ev["sources"]])))
    return [row for _,row in results]
