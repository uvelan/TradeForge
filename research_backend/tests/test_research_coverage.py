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


def test_suspension_is_evidence_scoped_and_correctable_without_rewriting_receipts(api):
    from test_company_history import LISTING, SOURCE, submit

    suspension = dict(SOURCE, kind="SUSPENSION", key="halt", venue="NSE", isin=LISTING["isin"],
                      start=DAYS[1], end=DAYS[3])
    submit(api, LISTING, dict(suspension, venue="BSE"), status=409)
    receipt = submit(api, LISTING, suspension)
    submit(api, dict(suspension, key="overlap"), status=409)
    session(DAYS[1])
    options = dict(clock="PUBLISHED", end=DAYS[3])
    before = check_report(api, **options)
    assert [r["reason"] for r in before["rows"]] == ["NO_SESSION", "SUSPENDED", "SUSPENDED", "NO_SESSION"]
    assert before["rows"][1]["expected"] == 0 and before["rows"][1]["session"] is None
    assert "UNEXPECTED_PRICES" in before["rows"][1]["strict_blockers"]
    assert check_report(api, end=DAYS[1])["rows"][1]["status"] == "COMPLETE"
    submit(api, dict(suspension, replaces=receipt["ids"][1], end=DAYS[2]))
    assert check_report(api, **options)["rows"][2]["reason"] == "NO_SESSION"
    assert api.get(ROOT + "/coverage/NSE/" + before["id"]).json() == before


def test_ended_listing_and_reused_ticker_do_not_inherit_another_issuers_history(api):
    from test_company_history import LISTING, SECOND, submit

    submit(api, dict(LISTING, end=DAYS[1], end_reason="DELISTED"))
    submit(api, dict(LISTING, start=DAYS[2], isin=SECOND), issuer="DEMO002")
    session(DAYS[2])
    old, gap, new = check_report(api, clock="PUBLISHED", end=DAYS[2])["rows"]
    assert old["issuer"] == "DEMO001"
    assert gap["reason"] == "DELISTED" and gap["expected"] == 0
    assert new["issuer"] == "DEMO002" and new["isin"] == SECOND
    assert new["reason"] == "ISIN_MISMATCH" and new["session"] is None


def test_adjustments_use_only_published_effective_actions_and_leave_raw_prices_untouched(api):
    from test_company_history import ISIN, LISTING, SOURCE, submit
    from research_backend.app.markets import research_inputs

    split = dict(SOURCE, key="a", kind="ACTION", action="SPLIT", isin=ISIN, ex_date=DAYS[1],
                 old_units=1, new_units=2)
    bonus = dict(split, key="b", action="BONUS", ex_date=DAYS[2], new_units=1)
    submit(api, LISTING, split, bonus)
    raw = session(DAYS[0])
    def series(day):
        current = session(day)
        info = research_inputs.issuer_at("NSE", "TEST", day, current["start"], archival=True, lifecycle=True)
        return research_inputs.split_series(raw, info)

    before, after, both = [series(day) for day in DAYS[:3]]
    assert len({raw["id"], before["id"], after["id"], both["id"]}) == 4
    assert [s["bars"][0][1] for s in (before, after, both)] == [10000, 5000, 2500]
    assert both["bars"][0][-1] == 40000 and len(both["references"]) == 2
    assert history.read(raw["id"])["bars"][0][1] == 10000
