"""Historical calendar pages must retain provider scope, time and publication evidence."""
import base64
import json
from datetime import UTC, datetime
from hashlib import sha1, sha256

import pytest

from research_backend.app.midnight_calendar import load_calendar
from scripts.midnight_calendar_normalize import normalize
from scripts.midnight_calendar_pages import FILTERS, parse_page
from scripts.midnight_calendar_supplement import supplement


RECORD = dict(url="https://www.forexfactory.com/calendar", format="html",
              captured="20240108090000", memento="Mon, 08 Jan 2024 09:00:00 GMT",
              retrieved_utc="2025-01-01T00:00:00Z")


def modern_page():
    settings = dict(begin_date="January 7, 2024", end_date="January 13, 2024",
                    impacts=[3, 2, 1, 0], currencies=list(range(1, 10)),
                    event_types=[1, 2, 3, 4, 5, 7, 8, 9, 10, 11])
    groups, rows = [], []
    for i, currency in enumerate(("EUR", "USD", "GBP", "All", "AUD", "JPY", "CAD")):
        midnight = int(datetime(2024, 1, 7 + i, 5, tzinfo=UTC).timestamp())
        item = dict(id=i, currency=currency, impactTitle="High Impact Expected", name="Release",
                    dateline=midnight + 4 * 3600, timeLabel="Tentative" if currency == "AUD" else "4:00am")
        groups.append(dict(dateline=midnight, events=[item]))
        rows.append(f'<tr data-event-id="{i}"></tr>')
    return (f'<html><script>window.calendarComponentStates[1] = {{days: {json.dumps(groups)}, '
            f'settings: {json.dumps(settings)}}}</script>'
            '<div>Calendar Time Zone: America/New York (GMT -5)</div>'
            '<span class="calendar__print-filters">Off</span>'
            '<table>' + "".join(rows) + '</table></html>').encode()


def test_page_ledger_and_as_of_blackouts(tmp_path):
    raw = modern_page()
    digest = base64.b32encode(sha1(raw).digest()).decode()
    name = RECORD["captured"] + "-" + digest + ".html"
    (tmp_path / name).write_bytes(raw)
    (tmp_path / (name + ".receipt.json")).write_text(json.dumps(RECORD))
    index = tmp_path / "pages.json"
    index.write_text(json.dumps([[RECORD["captured"], url, digest] for url in
                                (RECORD["url"], RECORD["url"] + "?currencies=USD",
                                 "https://example.org/calendar")]))
    baseline = tmp_path / "baseline.json"
    baseline.write_text("[]")
    ledger = tmp_path / "ledger.json"
    supplement(tmp_path, baseline, ledger, [], [index])
    records = json.loads(ledger.read_bytes())
    assert len(records) == 1 and records[0]["sha256"] == sha256(raw).hexdigest()
    output = tmp_path / "calendar.json"
    normalize(tmp_path, ledger, output, tmp_path / "audit.json")
    calendar = load_calendar(output)

    def status(day, hour, minute=0, base="GBP"):
        at = int(datetime(2024, 1, day, hour, minute, tzinfo=UTC).timestamp())
        return calendar.evidence((base, "USD"), at, 30)["status"]

    assert status(8, 8, 59) == "UNKNOWN_CALENDAR"
    assert status(8, 9) == "NEWS_BLACKOUT"
    assert status(10, 8, 30) == "NEWS_BLACKOUT"  # All currencies, inclusive boundary
    assert status(10, 9, 31) == "PASS"
    assert status(11, 8, base="AUD") == "UNKNOWN_CALENDAR"
    assert status(11, 8) == "PASS"


@pytest.mark.parametrize(("old", "new"), [
    (b">Off<", b">On<"),
    (b"[3, 2, 1, 0]", b"[3, 2, 1]"),
    (b"January 13", b"January 12"),
    (b"GMT -5", b"GMT -4"),
    (b"4:00am", b"4:15am"),
    (b'data-event-id="2"', b'data-event-id="8"'),
    (b"</html>", b""),
])
def test_reject_incomplete_or_inconsistent_page(old, new):
    raw = modern_page()
    assert old in raw
    with pytest.raises(ValueError):
        parse_page(raw.replace(old, new), RECORD)


def test_masked_month_is_never_assigned_a_clock():
    raw = modern_page().replace(b'"4:00am"', b'"Sep Data", "timeMasked": true', 1)
    with pytest.raises(ValueError, match="high-impact release month"):
        parse_page(raw, RECORD)
    medium = raw.replace(b"High Impact Expected", b"Medium Impact Expected", 1)
    assert parse_page(medium, RECORD)[1][0][-1] is True
    with pytest.raises(ValueError):
        parse_page(medium.replace(b'"timeMasked": true', b'"timeMasked": false'), RECORD)


def test_no_nearest_capture_or_filtered_url():
    with pytest.raises(ValueError, match="capture time"):
        parse_page(modern_page(), dict(RECORD, captured="20240108090001"))
    with pytest.raises(ValueError, match="vendor page"):
        parse_page(modern_page(), dict(RECORD, url=RECORD["url"] + "?week=this&impacts=3"))


def test_legacy_clock_sharing_only_within_same_day():
    controls = "".join(f'<input name="flex[Calendar_mainCal][{k}]" type="checkbox" checked value="{k}">'
                       for k in sorted(FILTERS))
    headings = [f'<tr class="calendar__row calendar__row--day-breaker"><td>{day}Jan {i+7}</td></tr>'
                for i, day in enumerate("Sun Mon Tue Wed Thu Fri Sat".split())]

    def row(i, clock):
        return (f'<tr class="calendar__row calendar_row nogrid" data-eventid="{i}">'
                f'<td class="calendar__time">{clock}</td><td class="calendar__currency">USD</td>'
                '<td class="calendar__impact calendar__impact--high"></td>'
                '<td class="calendar__event-title">Test</td></tr>')

    raw = ('<html><div>Calendar Time Zone: GMT -5 (DST Off)</div>'
           '<span class="calendar__print-filters">Off</span>'
           '<input name="flex[Calendar_mainCal][begindate]" value="January 7, 2024">'
           '<input name="flex[Calendar_mainCal][enddate]" value="January 13, 2024">'
           + controls + '<table>' + headings[0] + row(1, "3:00am") + row(2, "")
           + "".join(headings[1:]) + '</table></html>')
    _, rows, _ = parse_page(raw.encode(), RECORD)
    assert rows[0][3] == rows[1][3] == datetime(2024, 1, 7, 8, tzinfo=UTC)
    with pytest.raises(ValueError, match="shared time"):
        parse_page(raw.replace(row(2, "") + headings[1], headings[1] + row(2, "")).encode(), RECORD)
    with pytest.raises(ValueError, match="selection"):
        parse_page(raw.replace(" checked", "", 1).encode(), RECORD)


def test_transition_layout_matches_each_rendered_day_currency_and_title():
    raw = modern_page().replace(b'"impactTitle":', b'"impactClass": "icon--ff-impact-red", "impactTitle":')
    for i, ccy in enumerate(("EUR", "USD", "GBP", "All", "AUD", "JPY", "CAD")):
        stamp = int(datetime(2024, 1, 7 + i, 5, tzinfo=UTC).timestamp())
        raw = raw.replace(f'<tr data-event-id="{i}"></tr>'.encode(), (
            f'<tr class="calendar__row" data-day-dateline="{stamp}">'
            f'<td class="calendar__currency">{ccy}</td><td class="calendar__event-title">Release</td>'
            '<td class="calendar__impact"><span class="icon icon--ff-impact-red"></span></td></tr>').encode())
    assert len(parse_page(raw, RECORD)[1]) == 7
    with pytest.raises(ValueError, match="rendered days"):
        parse_page(raw.replace(b">USD<", b">EUR<"), RECORD)
