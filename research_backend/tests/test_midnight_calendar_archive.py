"""Verify normalization at source boundaries, including changed and withdrawn schedules."""
import base64
import gzip
import json
from datetime import UTC, datetime
from hashlib import sha1, sha256

import pytest

from research_backend.app.midnight_calendar import load_calendar
from scripts.midnight_calendar_normalize import normalize, parse, scope


def utc(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp())


def export(capture, revised, cache):
    items = [
        ("JPY", "First", "2026-01-12T02:00:00-05:00", "Low"),
        ("CAD", "Second", "2026-01-13T02:00:00-05:00", "Low"),
        ("EUR", "Third", "2026-01-16T02:00:00-05:00", "Low"),
        ("AUD", "Untimed", "2026-01-14T19:00:00-05:00", "High"),
        ("GBP", "Release", "2026-01-15T05:00:00-05:00" if revised else "2026-01-15T02:00:00-05:00", "High"),
    ]
    if not revised:
        items.append(("All", "Global", "2026-01-15T04:00:00-05:00", "High"))
    raw = gzip.compress(json.dumps([dict(country=c, title=t, date=d, impact=i) for c,t,d,i in items]).encode())
    fn = capture + ".json"
    (cache / fn).write_bytes(raw)
    return dict(captured=capture, format="json", archive="https://example.test/archived", url="https://example.test/export",
                cdx_digest=base64.b32encode(sha1(raw).digest()).decode(), file=fn,
                sha256=sha256(raw).hexdigest(), retrieved_utc="2026-12-01T00:00:00Z")


def test_raw_snapshot_replacement_and_untimed_coverage(tmp_path):
    records = [export("20260112000000",False,tmp_path), export("20260115071000",True,tmp_path)]
    index = tmp_path / "index.json"
    index.write_text(json.dumps(records))
    out = tmp_path / "normalized.json"
    normalize(tmp_path, index, out, tmp_path / "audit.json")
    cal = load_calendar(out)

    def verdict(when, base):
        return cal.evidence((base,"USD"), utc(when), 30)["status"]

    assert verdict("2026-01-15T07:05", "GBP") == "NEWS_BLACKOUT"
    assert verdict("2026-01-15T07:10", "GBP") == "PASS"
    assert verdict("2026-01-15T09:00", "GBP") == "PASS"
    assert verdict("2026-01-15T09:30", "GBP") == "NEWS_BLACKOUT"
    assert verdict("2026-01-15T07:10", "AUD") == "UNKNOWN_CALENDAR"
    assert verdict("2026-01-16T06:00", "AUD") == "PASS"

    (tmp_path / records[0]["file"]).write_bytes(b"other bytes")
    with pytest.raises(ValueError, match="digest mismatch"):
        normalize(tmp_path, index, out, tmp_path / "audit.json")


def test_partial_population_and_incomplete_payload_are_rejected():
    rows = parse(b'[{"title":"One","country":"GBP","impact":"High","date":"2026-01-15T02:00:00-05:00"}]', "json")
    with pytest.raises(ValueError, match="population"):
        scope(rows)
    with pytest.raises(ValueError, match="Unterminated"):
        parse(b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n", "ics")


def test_unreadable_intervening_revision_suspends_clearance(tmp_path):
    early = export("20260112000000", False, tmp_path)
    later = export("20260115071000", True, tmp_path)
    missing = dict(early, captured="20260114060000", error="unavailable")
    del missing["sha256"]
    index = tmp_path / "index.json"
    index.write_text(json.dumps([early, missing, later]))
    output = tmp_path / "calendar.json"
    normalize(tmp_path, index, output, tmp_path / "audit.json")
    calendar = load_calendar(output)
    currencies = ("GBP", "USD")
    assert calendar.evidence(currencies, utc("2026-01-14T05:59:59"), 30)["status"] == "PASS"
    gap = calendar.evidence(currencies, utc("2026-01-14T06:00:00"), 30)
    assert gap["status"] == "UNKNOWN_CALENDAR"
    assert any(s.get("hash_basis") == "canonical CDX metadata only" for s in gap["sources"])
    assert calendar.evidence(currencies, utc("2026-01-15T07:03:00"), 30)["status"] == "NEWS_BLACKOUT"
    assert calendar.evidence(currencies, utc("2026-01-15T07:10:00"), 30)["status"] == "PASS"


@pytest.mark.parametrize("missing_format", ["xml", "ics"])
def test_unresolved_simultaneous_revision_cannot_clear_session(tmp_path, missing_format):
    good = export("20260112000000", False, tmp_path)
    missing = dict(good, format=missing_format, error="unavailable")
    del missing["sha256"]
    later = export("20260115071000", True, tmp_path)
    index = tmp_path / "index.json"
    index.write_text(json.dumps([good, missing, later]))
    output = tmp_path / "calendar.json"
    normalize(tmp_path, index, output, tmp_path / "audit.json")
    calendar = load_calendar(output)
    def status(t):
        return calendar.evidence(("GBP", "USD"), utc(t), 30)["status"]
    assert status("2026-01-14T06:00") == "UNKNOWN_CALENDAR"
    assert status("2026-01-15T07:03") == "NEWS_BLACKOUT"
    assert status("2026-01-15T07:10") == "PASS"


def test_cached_acquisition_preserves_capture_times_and_unverified_gaps(tmp_path):
    from scripts.midnight_calendar_acquire import cached_records
    row = export("20260112000000", False, tmp_path)
    original = {k: row[k] for k in ("captured", "format", "url", "cdx_digest")}
    path = tmp_path / (row["captured"] + "-" + row["cdx_digest"] + ".json")
    (tmp_path / row["file"]).rename(path)
    receipt = dict(memento="Mon, 12 Jan 2026 00:00:00 GMT", retrieved_utc=row["retrieved_utc"])
    path.with_suffix(".json.receipt.json").write_text(json.dumps(receipt))
    rows = [dict(original, captured="20260111090000"), original, dict(original, format="xml"),
            dict(original, cdx_digest="A" * 32)]
    copy, direct, other_format, other_digest = cached_records(tmp_path, rows)
    assert copy["captured"] == rows[0]["captured"] and copy["witness"] == direct["archive"]
    assert copy["sha256"] == direct["sha256"] == row["sha256"]
    assert "sha256" not in other_format and "sha256" not in other_digest
    path.write_bytes(b"altered")
    with pytest.raises(ValueError, match="Local cache"):
        cached_records(tmp_path, rows)
