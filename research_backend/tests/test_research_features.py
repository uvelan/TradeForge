"""Synthetic tests for exact feature reuse, same-time history and pinned publication boundaries."""

from copy import deepcopy

import pytest
from fastapi import HTTPException
from test_feature_cache import A, BASE, STREAM, clock, publish, quote  # noqa: F401
from test_research_lab import DAYS, ROOT, api, cash_api, identity, session  # noqa: F401
from test_research_prefix import feed_url

from research_backend.app import db
from research_backend.app.markets import calendar, research_features as features, research_stream


def test_median_of_totals_is_independent_of_intraday_volume():
    current = [12,10,9,11,8]
    prior = [[10,2,2,2,2],[2,10,2,2,2],[2,2,10,2,2],[2,2,2,10,2],[2,2,2,2,100]]
    normal = [8,7,9,8,6,10,8,7,9,8]
    # Current 50, earlier intraday 80, prior totals 18, 18, 18, 18, 108.
    data = dict(venue="NSE", symbol="TEST", provider="KITE_NSE", basis="TRADE",
                scale=100, through=1800000, source="M1")
    bars = [[i * 60000, 100, 110, 90, 100, n] for i, n in enumerate([10] * 15 + normal + current)]
    result = features.archived(data, bars, data["through"], prior)
    assert result["same_time_volume"] == 2.77778 and result["intraday_volume"] == 1.25
    assert features.relative_volume(current, prior[:4]) is None
    assert features.relative_volume(current, [[0] * 5] * 5) is None
    assert features.relative_volume(current, [[None] * 5] * 5) is None
    with pytest.raises(HTTPException):
        features.archived(data, bars, data["through"] - 1, prior)


def test_exact_cache_rewind_revision_unrelated_symbol_and_eviction(api):
    raw = session(DAYS[0])
    features._features.cache_clear()
    original = research_stream.replay(raw)
    assert features._features.cache_info().hits == 0
    rewind = dict(raw, through=raw["start"] + 60 * 60000, bars=raw["bars"][:60])
    result = research_stream.replay(rewind)
    assert result == original[:2] and features._features.cache_info().hits == 2
    result[0]["signal"]["side"] = "SELL"
    assert research_stream.replay(raw) == original
    changed = deepcopy(raw)
    changed["bars"][30][-1] += 1
    changed_features = research_stream.replay(changed)
    assert changed_features[0] == original[0]
    assert changed_features[1]["features"]["id"] != original[1]["features"]["id"]
    for n in range(513):
        other = features.archived(dict(raw, symbol=f"S{n}"), raw["bars"][:30], original[0]["cutoff_ms"])
        assert other["id"] != original[0]["features"]["id"]
    assert features._features.cache_info().currsize == 512
    misses = features._features.cache_info().misses
    assert research_stream.replay(raw) == original
    assert features._features.cache_info().misses > misses


def test_pin_distinguishes_coverage_from_recomputed_prior_evidence(api):
    identity(api)
    for day in DAYS:
        session(day)
    session(DAYS[-1], index=True)
    url = feed_url(api).replace("/signals?", "/snapshot?")
    assert api.post(url).status_code == 403
    first = api.post(url, json={})
    assert first.status_code == 200, first.text
    data = first.json()
    assert data == api.post(url, json={}).json()
    assert data["signals"][0]["features"]["same_time_volume"] == 1
    first_signal = data["signals"][0]
    assert first_signal["review"]["disposition"] == "ABSTAIN"
    assert "FEED_INELIGIBLE" in first_signal["review"]["vetoes"]
    assert first_signal["review"]["decision_id"] == first_signal["id"]
    link = ROOT + "/snapshot/NSE/" + data["id"]
    calendar.save(calendar.Override(venue="NSE", day=DAYS[0], closed=True, reference="late correction"))
    changed = api.post(url, json={}).json()
    assert changed["id"] != data["id"]
    assert changed["signals"][0]["features"]["same_time_volume"] is None
    assert changed["signals"][0]["id"] == data["signals"][0]["id"]
    assert api.get(link).json() == data
    assert api.get(link.replace("NSE", "BSE")).status_code == 404


def test_pinned_quote_cache_never_supplies_trade_volume(clock):
    first = publish([quote(1), quote(61000)], 61999)
    last = publish([quote(61000)], 62000)
    with db.transaction() as conn:
        conn.execute("BEGIN")
        def read(checkpoint):
            return features.recorded(conn, STREAM, A, cutoff=BASE + 180000, checkpoint=checkpoint)
        assert read(first["checkpoint"])["bars"] == []
        now = read(last["checkpoint"])
        assert len(now["bars"]) == 1 and now["same_time_volume"] is None
        assert now["reason"] == "NO_TRADE_VOLUME" and not now["order_authority"]
        with pytest.raises(HTTPException):
            read("0" * 64)


def test_premarket_snapshot_is_opt_in_offline_and_discarded_if_calendar_changes(api, monkeypatch):
    import asyncio
    from pydantic import ValidationError
    from research_backend.app.markets import automation, learning, providers, research_lab
    from research_backend.app.markets.contracts import timestamp

    assert automation.Schedule(venue="NSE", enabled=True).research_provider is None
    with pytest.raises(ValidationError):
        automation.Schedule(venue="NSE", enabled=True, research_provider="KITE_BSE")
    day = "2025-01-14"
    now = timestamp(day + "T09:00:00+05:30")
    monkeypatch.setattr(providers, "now", lambda: now)
    monkeypatch.setattr(learning, "premarket", lambda venue: dict(rows=[dict(symbol="TEST")], asof=now))
    monkeypatch.setattr(research_lab, "desk", lambda *a: {})
    session(DAYS[-1])
    spec = automation.Schedule(venue="NSE", enabled=True, research_provider="UPSTOX")
    automation.configure(spec)
    report = asyncio.run(automation.collect(spec, day, "PREMARKET"))
    assert not report["failures"] and not report["routing"]
    briefing = report["results"]["research_v2"]
    assert briefing["day"] == DAYS[-1] and not briefing["order_authority"]
    assert briefing["rows"][0]["last_window"]["review"]["disposition"] == "ABSTAIN"
    assert asyncio.run(automation.collect(spec, day, "PREMARKET")) is None
    assert not db.rows("SELECT id FROM desk_report WHERE kind LIKE 'CASH_SNAPSHOT_V2/%'")
    tomorrow = "2025-01-15"
    assert automation.claim(spec, tomorrow, "PREMARKET") is None
    now = timestamp(tomorrow + "T09:00:00+05:30")
    token = automation.claim(spec, tomorrow, "PREMARKET")
    assert token
    calendar.save(calendar.Override(venue="NSE", day=tomorrow, closed=True, reference="late notice"))
    skipped = automation.publish(spec, tomorrow, "PREMARKET", token, dict(research_v2=briefing), {})
    assert skipped["skip"] and "research_v2" not in skipped["results"]
