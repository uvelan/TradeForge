from datetime import date

import pytest

from research_backend.app import midnight_calendar as calendars
from research_backend.app.midnight_market import Bar, aggregate, stamp


def test_rollover_is_only_for_previous_fx_levels():
    from research_backend.app.midnight_market import previous_fx_day

    start = stamp(date(2026, 12, 15), 17)
    minutes = {t: Bar(t, 100, 120, 90, 110, 1) for t in range(start, start + 86400, 60)}
    minutes[start + 60] = Bar(start + 60, 102, 180, 70, 110, 7)
    for i in (0, 2, 3, 4):
        del minutes[start + 60*i]
    assert aggregate(minutes, start, 86400) is None
    assert previous_fx_day(minutes, start, start + 86400) == Bar(start, 102, 180, 70, 110, 1442)
    del minutes[start + 300]
    assert previous_fx_day(minutes, start, start + 86400) is None
    assert previous_fx_day({}, start, start + 86400) is None


def test_rollover_policy_is_pinned_separately():
    from research_backend.app.strategy_midnight import source_inputs
    original = next(calendars.registered_runs(calendars.BUNDLED))[0]
    assert source_inputs("absent", original)[1] == original
    current = source_inputs("absent")[1]
    assert current["version"] == 3 and current["id"] != original["id"]
    assert calendars.resolve_run(current["id"], calendars.BUNDLED)[0] == current


def test_extended_calendar_obeys_original_capture_time(tmp_path, monkeypatch):
    monkeypatch.setattr("research_backend.app.midnight_weekly.CACHE", tmp_path)
    from research_backend.app.midnight_weekly import calendar_for_day
    base = calendars.load_calendar(calendars.BUNDLED / "ff-restored.json")
    cal = calendar_for_day(date(2026, 12, 16), base, refresh=False)
    def gate(day, currency):
        return cal.evidence((currency, "USD"), stamp(date(2026, 12, day), 2), 30)["status"]
    assert gate(14, "GBP") == "UNKNOWN_CALENDAR"
    assert gate(16, "GBP") == "NEWS_BLACKOUT"
    assert gate(16, "AUD") == "PASS"
    assert calendar_for_day(date(2026, 12, 16), None, refresh=False) is None


def test_weekly_update_does_not_rewrite_history():
    from research_backend.app import midnight_weekly as weekly
    import json

    day = date(2026, 12, 16)
    when = stamp(day, 2)
    snap = [
        dict(country=currency, title="Release", impact="Low", date=f"2026-12-{d}T03:00:00-05:00")
        for d, currency in [(14, "EUR"), (15, "CAD"), (16, "JPY"), (17, "CHF"), (18, "GBP")]
    ]
    snap.append(dict(country="AUD", title="Speech", impact="High", date="2026-12-16T02:00:00-05:00"))
    doc = weekly.empty_document()
    weekly.append_snapshot(doc, json.dumps(snap).encode(), day, when - 30)
    weekly.append_snapshot(doc, json.dumps(snap[:-1]).encode(), day, when + 30)
    cal = calendars.Calendar(doc, "test")
    def verdict(t):
        return cal.evidence(("AUD", "USD"), t, 30)["status"]
    assert verdict(when - 31) == "UNKNOWN_CALENDAR"
    assert verdict(when) == "NEWS_BLACKOUT"
    assert verdict(when + 30) == "PASS"
    with pytest.raises(ValueError):
        weekly.append_snapshot(doc, b"[]", day, when + 60)
    with pytest.raises(ValueError):
        weekly.append_snapshot(doc, json.dumps(snap).encode(), date(2026, 12, 23), when + 60)

def test_unavailable_feed_never_clears_an_unknown_week(tmp_path, monkeypatch):
    from research_backend.app import midnight_weekly as weekly
    from datetime import datetime

    day = date(2027, 1, 13)
    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return datetime.fromtimestamp(stamp(day, 2), tz)

    attempts = []
    def offline():
        attempts.append(True)
        raise OSError("offline")

    monkeypatch.setattr(weekly, "datetime", Clock)
    monkeypatch.setattr(weekly, "CACHE", tmp_path)
    monkeypatch.setattr(weekly, "_fetch", offline)
    base = calendars.load_calendar(weekly.EXTENSION)
    for _ in range(2):
        cal = weekly.calendar_for_day(day, base)
        assert cal.evidence(("GBP", "USD"), stamp(day, 2), 30)["status"] == "UNKNOWN_CALENDAR"
    assert len(attempts) == 1
    assert not list(tmp_path.iterdir())


def test_archive_query_is_bounded_by_requested_dates(tmp_path, monkeypatch):
    from scripts import midnight_calendar_acquire as acquire
    from urllib.parse import parse_qs, urlsplit

    queries = []
    def get(url):
        queries.append(parse_qs(urlsplit(url).query))
        return b"[]", url, {}

    monkeypatch.setattr(acquire, "get", get)
    assert acquire.index_rows(tmp_path/"index.json", "20261201", "20261216") == []
    assert len(queries) == 4
    assert all(q["from"] == ["20261201"] and q["to"] == ["20261216"] for q in queries)
    with pytest.raises(ValueError):
        acquire.index_rows(tmp_path/"index.json", "20261217", "20261216")
