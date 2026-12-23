"""The native price screen may use only the bars in its scheduled window."""

from copy import deepcopy

import pytest

from test_research_lab import DAYS, ROOT, api, cash_api, session  # noqa: F401
from research_backend.app.markets import history, research_stream
from research_backend.app.markets.contracts import Session
from research_backend.app.markets.research_lab import MINUTE


def test_later_gap_and_revision_do_not_erase_morning_signal(api):
    full = session(DAYS[0])
    expected = research_stream.replay(full)
    assert len(expected) == 11 and expected[0]["side"] == "BUY"
    assert expected[0]["reason"] is None
    for n in (30, 60, 90, 151, 375):
        prefix = dict(full, bars=full["bars"][:n], through=full["start"] + n * MINUTE)
        assert research_stream.replay(prefix) == expected[:n // 30]
    changed = deepcopy(full)
    changed["bars"][31][5] += 1
    assert research_stream.replay(changed)[0] == expected[0]
    assert research_stream.replay(changed)[1]["id"] != expected[1]["id"]
    del changed["bars"][200]
    result = research_stream.replay(changed)
    assert result[0] == expected[0]
    assert result[6]["reason"] == "MINUTE_GAPS" and result[6]["signal"] is None
    assert result[7:] == expected[7:]


def test_partial_day_screen_does_not_claim_executable_trades(api):
    spec = Session(venue="NSE", symbol="TEST", day=DAYS[0])
    start, end = [int(t.timestamp()*1000) for t in spec.bounds]
    bars = [[t, 100, 100, 100, 100, 1000] for t in range(start, end, MINUTE)]
    bars[29][2] = bars[29][4] = 105
    bars[29][5] = 5000
    del bars[45]
    history.publish(spec, "KITE_NSE", "TRADE", "M1", bars, end)
    query = dict(venue="NSE", provider="KITE_NSE", symbols=["TEST"], start=DAYS[0], end=DAYS[0])
    report = api.post(ROOT + "/coverage", json=query).json()
    assert report["rows"][0]["status"] == "PARTIAL"
    url = ROOT + "/coverage/NSE/" + report["id"] + "/signals"
    screen = api.get(url, params={"offset": 0}).json()
    assert set(screen["headlines"]) == {"TEST", "*"}
    assert screen["headlines"]["TEST"] == {"items": [], "omitted": 0}
    assert screen["signals"][0]["side"] == "BUY" and screen["signals"][0]["reason"] is None
    assert screen["signals"][1]["reason"] == "MINUTE_GAPS"
    assert not screen["order_authority"] and screen["promotion"] == "BLOCKED"
    assert all("trade" not in s and s["clock"] == "PUBLISHED" for s in screen["signals"])
    assert api.get(url, params={"offset": -1}).status_code == 422
    assert api.get(url.replace("NSE", "BSE"), params={"offset": 0}).status_code == 404


def feed_url(api, provider="UPSTOX", clock="PUBLISHED"):
    query = dict(venue="NSE", provider=provider, symbols=["TEST"], start=DAYS[-1], end=DAYS[-1], clock=clock)
    report = api.post(ROOT + "/coverage", json=query).json()
    return ROOT + "/coverage/NSE/" + report["id"] + "/signals?offset=0"


def test_feed_tracks_prior_revisions_and_explicit_sector_provenance(api):
    from test_research_lab import identity
    from research_backend.app import db
    from research_backend.app.markets import disputes

    identity(api)
    for day in DAYS[1:]:
        current = session(day)
    session(DAYS[0], "KITE_NSE")
    url = feed_url(api)
    feed = api.get(url).json()["feed"]
    assert len(feed["prior"]) == 5 and feed["prior"][-1]["reason"] == "no_session"
    assert feed["prior"][-1]["missing"] == 375
    assert feed["sector"]["reason"] == "no_sector_index"
    original = session(DAYS[0])
    index = session(DAYS[-1], index=True)
    observed = api.get(url).json()["feed"]
    assert observed["sector"]["session"] == index["id"] and observed["sector"]["source"]
    assert [r["day"] for r in observed["prior"]] == list(reversed(DAYS[:-1]))
    assert all(r["status"] == "matched" and r["aligned_missing"] == 0 for r in observed["prior"])
    assert not observed["eligible"] and observed["blockers"] == ["RETROSPECTIVE"]
    assert observed["id"] == api.get(url).json()["feed"]["id"]
    bars = deepcopy(original["bars"])
    bars[0][-1] += 1
    spec = Session(venue="NSE", symbol="TEST", day=DAYS[0])
    history.publish(spec, "UPSTOX", "TRADE", original["source"], bars, original["end"])
    assert api.get(url).json()["feed"]["prior"][-1]["status"] == "disputed"
    with db.transaction() as conn:
        disputes.select(conn, original["id"], "reviewer", "Verified original", current["end"])
    resolved = api.get(url).json()["feed"]["prior"][-1]
    assert resolved["status"] == "matched" and resolved["session"] == original["id"]
    assert len(resolved["revisions"]) == 2 and resolved["adjusted_revision"] != original["id"]


def test_feed_skips_holiday_aligns_late_open_and_rechecks_calendar(api):
    from test_research_lab import identity
    from research_backend.app.markets import calendar

    identity(api)
    holiday = calendar.Override(venue="NSE", day=DAYS[0], closed=True, reference="test closure")
    calendar.save(holiday)
    late = calendar.Override(venue="NSE", day="2025-01-03", closed=False, start="10:15", reference="late")
    calendar.save(late)
    for day in [late.day, *DAYS[1:]]:
        session(day, "KITE_NSE")
    session(DAYS[-1], "KITE_NSE", True)
    url = feed_url(api, "KITE_NSE")
    row = api.get(url).json()["feed"]["prior"][-1]
    assert row["day"] == late.day and row["reason"] == "wall_clock_gap"
    assert row["missing"] == 0 and row["aligned_missing"] == 60
    calendar.save(late.model_copy(update={"start": "09:15"}))
    assert api.get(url).json()["feed"]["prior"][-1]["reason"] == "calendar_changed"
    calendar.save(holiday.model_copy(update={"day": DAYS[-1]}))
    assert "calendar_changed" in api.get(url).json()["feed"]["blockers"]


def test_feed_declines_unrelated_provider_and_stale_membership(api):
    from test_company_history import LISTING, MEMBER, SOURCE, submit

    submit(api, LISTING, dict(MEMBER, start=DAYS[2]),
           dict(SOURCE, key="sector", kind="SECTOR", sector="Technology", start=DAYS[0]))
    for day in DAYS:
        session(day)
    session(DAYS[-1], index=True)
    rows = api.get(feed_url(api)).json()["feed"]["prior"]
    assert rows[-1]["reason"] == "stale_membership"
    assert rows[0]["status"] == "matched"
    session(DAYS[-1], "YAHOO")
    feed = api.get(feed_url(api, "YAHOO")).json()["feed"]
    assert not feed["eligible"] and feed["sector"]["reason"] == "unsupported_provider"
    assert all(r["session"] is None for r in feed["prior"])


def test_strict_feed_with_verified_issuer_uses_received_financials(api, monkeypatch):
    from test_company_history import FILING, submit
    from test_research_lab import identity
    from research_backend.app.markets import providers
    from research_backend.app.markets.contracts import timestamp

    monkeypatch.setattr(providers, "now", lambda: timestamp("2025-01-03T10:00:00+05:30"))
    identity(api)
    submit(api, dict(FILING, period="2024-12-31", published="2025-01-02T12:00:00+05:30"))
    monkeypatch.setattr(providers, "now", lambda: timestamp("2025-01-14T10:00:00+05:30"))
    for day in DAYS:
        session(day)
    session(DAYS[-1], index=True)
    url = feed_url(api, clock="RECEIVED")
    review = api.get(url).json()
    assert review["feed"]["eligible"] and not review["order_authority"]
    assert review["fundamentals"]["ratios"]["net_margin_pct"]["value"] == 35
    assert api.get(feed_url(api)).json()["fundamentals"] is None
    assert api.get(url.replace("NSE", "BSE")).status_code == 404


def test_sector_and_price_gaps_beyond_cutoff_cannot_change_earlier_review(api):
    from research_backend.app.markets import research_feed

    full = session(DAYS[0], index=True)
    feed = dict(venue="NSE", provider="UPSTOX", prior=[], blockers=[],
                sector=dict(status="matched", session=full["id"], evidence=[]))
    first = full["start"] + 30 * MINUTE
    expected = research_feed.at_cutoff(feed, first, full)
    partial = dict(full, id="b" * 64, bars=full["bars"][:75] + full["bars"][76:])
    feed["sector"].update(status="partial", session=partial["id"])
    feed["blockers"] = ["MINUTE_GAPS", "index_gaps"]
    assert research_feed.at_cutoff(feed, first, partial) == expected
    assert not research_feed.at_cutoff(feed, first + 60 * MINUTE, partial)["eligible"]


@pytest.mark.parametrize("prior_start", [0, 1])
def test_conflicting_afternoon_sector_revisions_retain_unanimous_morning_prefix(api, monkeypatch, prior_start):
    from test_research_lab import identity
    from research_backend.app.markets import providers
    from research_backend.app.markets.contracts import timestamp

    monkeypatch.setattr(providers, "now", lambda: timestamp("2025-01-03T10:00:00+05:30"))
    identity(api)
    monkeypatch.setattr(providers, "now", lambda: timestamp("2025-01-14T10:00:00+05:30"))
    for day in DAYS[prior_start:]:
        session(day)
    original = session(DAYS[-1], index=True)
    url = feed_url(api, clock="RECEIVED")
    before = api.get(url).json()["signals"]
    bars = deepcopy(original["bars"])
    bars[200][4] += 1
    history.publish(Session(venue="NSE", day=DAYS[-1], symbol="SECTOR"), "UPSTOX",
                    "INDEX", original["source"], bars, original["end"])
    later = api.get(url).json()
    assert later["feed"]["sector"]["reason"] == "disputed_index"
    assert later["signals"][:6] == before[:6]
    assert "disputed_index" in later["signals"][6]["risk_context"]["blockers"]


def test_reversed_partition_completion_preserves_warmup_before_first_entry_and_ignores_exit(api):
    from contextlib import closing
    import pytest
    from fastapi import HTTPException
    from research_backend.app.evaluation_pool import Pool, Task

    full = session(DAYS[0])
    expected = research_stream.replay(full)
    limits = [full["start"] + n * MINUTE for n in (0, 29, 30, 71, 120, 300, 375)]
    assert not research_stream.replay(full, through_ms=limits[1])
    batches = list(zip(limits, limits[1:]))
    with closing(Pool(workers=2)) as pool:
        jobs = [Task(f"part{i}", (), lambda _, lo=a, hi=b: research_stream.replay(
            full, after_ms=lo, through_ms=hi)) for i, (a, b) in reversed(list(enumerate(batches)))]
        results = pool.evaluate(jobs, 5000)
    assert [r for i in range(len(jobs)) for r in results[f"part{i}"]["value"]] == expected
    partial = deepcopy(full)
    del partial["bars"][30]
    assert research_stream.replay(partial)[0] == expected[0]
    partial["bars"].append(partial["bars"][-1])
    assert research_stream.replay(partial, through_ms=limits[2]) == expected[:1]
    with pytest.raises(HTTPException):
        research_stream.replay(full, through_ms=full["through"] + MINUTE)
    with pytest.raises(HTTPException):
        research_stream.replay(full, clock="RECEIVED")
