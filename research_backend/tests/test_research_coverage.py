"""Calendar-driven inventory with price evidence independent of admission."""

from test_research_lab import DAYS, ROOT, api, cash_api, identity, session  # noqa: F401
from research_backend.app.markets import calendar, history
from research_backend.app.markets.contracts import Session


def query(**changes):
    return dict(dict(venue="NSE", provider="UPSTOX", symbols=["TEST"], start=DAYS[0], end=DAYS[0]), **changes)


def check_report(api, **changes):
    response = api.post(ROOT + "/coverage", json=query(**changes))
    assert response.status_code == 200, response.text
    return response.json()


def test_missing_unknown_and_closed_have_different_denominators(api):
    data = check_report(api, start="2025-01-05", end=DAYS[1])
    assert data["counts"] == {"INELIGIBLE": 1, "MISSING": 2}
    assert [r["expected"] for r in data["rows"]] == [0, 375, 375]
    unknown = check_report(api, venue="BSE")["rows"][0]
    assert unknown["status"] == "UNKNOWN_CALENDAR" and unknown["expected"] is None
    assert data["order_authority"] is False and data["promotion"] == "BLOCKED"
    assert api.post(ROOT + "/coverage", json=query(provider="KITE_BSE")).status_code == 422
    assert api.post(ROOT + "/coverage", json=query(symbols=["A", "B"], end="2025-12-31")).status_code == 422


def test_inventory_preserves_receipt_across_later_import_and_calendar_change(api):
    before = check_report(api)
    identity(api)
    original = session(DAYS[0])
    after = check_report(api)
    assert after["id"] != before["id"]
    assert after == check_report(api)
    row = after["rows"][0]
    assert row["status"] == "COMPLETE" and row["session"] == original["id"]
    assert row["issuer"] is None and "NO_DATED_LISTING" in row["strict_blockers"]
    retrospective = check_report(api, clock="PUBLISHED")["rows"][0]
    assert retrospective["issuer"] == "DEMO001" and retrospective["evidence"]
    assert "RETROSPECTIVE" in retrospective["strict_blockers"]
    assert check_report(api, provider="KITE_NSE")["counts"] == {"MISSING": 1}
    calendar.save(calendar.Override(venue="NSE", day=DAYS[0], closed=False, start="10:15", reference="changed"))
    assert check_report(api)["rows"][0]["reason"] == "CALENDAR_CHANGED"
    for saved in (before, after):
        assert api.get(ROOT + "/coverage/NSE/" + saved["id"]).json() == saved
        assert api.get(ROOT + "/coverage/BSE/" + saved["id"]).status_code == 404
    assert api.get(ROOT + "?venue=NSE").json()["runs"] == []


def test_partial_revisions_never_silently_merge_or_bypass_quarantine(api):
    spec = Session(venue="NSE", symbol="TEST", day=DAYS[0])
    start, end = [int(t.timestamp() * 1000) for t in spec.bounds]
    bars = [[t, 10, 10, 10, 10, 1] for t in range(start, end, 60000)]
    del bars[20:25]
    history.publish(spec, "KITE_NSE", "TRADE", "M1", bars, end)
    row = check_report(api, provider="KITE_NSE")["rows"][0]
    assert row["status"] == "PARTIAL" and row["observed"] == 370
    assert row["gaps"] == [[start + 20 * 60000, start + 25 * 60000]]
    bars[0][-1] += 1
    history.publish(spec, "KITE_NSE", "TRADE", "M1", bars, end)
    row = check_report(api, provider="KITE_NSE")["rows"][0]
    assert row["status"] == "DISPUTED" and len(row["revisions"]) == 2
    assert row["session"] is None and row["observed"] is None


def test_holiday_and_split_session_coverage(api):
    calendar.save(calendar.Override(venue="NSE", day=DAYS[0], closed=True, reference="holiday"))
    calendar.save(calendar.Override(venue="NSE", day=DAYS[1], closed=False, reference="break",
                                    breaks=[["10:00", "10:15"]]))
    report = check_report(api, end=DAYS[-2])
    assert report["counts"] == {"INELIGIBLE": 1, "MISSING": 4}
    assert report["rows"][1]["expected"] == 360
    assert len(report["rows"][1]["gaps"]) == 2
