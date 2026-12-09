import pytest

from research_backend.app.indicators import Bar
from research_backend.app.smt import confirmation_timing, detect_smt


def bars(values):
    return [Bar(time=i * 60, open=value, high=value + 1, low=value - 1, close=value)
            for i, value in enumerate(values)]


def test_smt_retains_confirmation_after_invalidation():
    primary = bars([10, 11, 14, 11, 10, 11, 16, 11, 10, 11, 12, 11])
    other = bars([22, 24, 29, 24, 22, 24, 27, 24, 22, 24, 31, 24])

    def detect(count):
        return detect_smt(primary[:count], other[:count], 2, 60, alignment_bars=0)

    assert detect(8) == []
    candidate, = detect(9)
    confirmed, = detect(10)
    invalidated, = detect(11)
    assert candidate["status"] == "SMT_CANDIDATE"
    assert confirmed["status"] == "SMT_CONFIRMED"
    assert invalidated["status"] == "SMT_INVALIDATED"
    assert confirmed["id"] == invalidated["id"] == candidate["id"]
    assert invalidated["confirmed_at"] == confirmed["confirmed_at"] == 600
    assert invalidated["transitions"][:2] == confirmed["transitions"]
    assert confirmed["primary"]["current"]["time"] == confirmed["comparison"]["current"]["time"] == 360


@pytest.mark.parametrize("alignment, expected", [(0, 0), (1, 1)])
def test_smt_matches_independently_confirmed_utc_pivots(alignment, expected):
    primary = bars([10, 11, 14, 11, 10, 11, 16, 11, 10, 11, 12, 11])
    other = bars([22, 23, 24, 29, 24, 22, 24, 27, 24, 22, 23, 22])
    events = detect_smt(primary, other, 2, 60, alignment_bars=alignment, confirmation_bars=0)
    assert len(events) == expected
    if events:
        assert events[0]["comparison"]["current"]["time"] - events[0]["primary"]["current"]["time"] == 60
        assert events[0]["confirmed_at"] == 600


def test_smt_requires_opposite_moves_and_price_tolerance():
    primary = bars([10000, 10001, 10004, 10001, 10000, 10001, 10006, 10001, 10000])
    same = bars([10000, 10001, 10004, 10001, 10000, 10001, 10005, 10001, 10000])
    opposite = bars([10000, 10001, 10004, 10001, 10000, 10001, 10002, 10001, 10000])
    assert not detect_smt(primary, same, 2, 60, alignment_bars=0, tolerance_bps=0)
    assert not detect_smt(primary, opposite, 2, 60, alignment_bars=0, tolerance_bps=3)
    assert len(detect_smt(primary, opposite, 2, 60, alignment_bars=0, tolerance_bps=0)) == 1
    assert not detect_smt(primary, opposite[:5] + opposite[6:], 2, 60, alignment_bars=0)


@pytest.mark.parametrize("relationship", ["POSITIVE", "INVERSE"])
@pytest.mark.parametrize("crossed_side", ["primary", "comparison"])
def test_intervening_wick_must_leave_both_prior_levels_intact(relationship, crossed_side):
    left = bars([10, 11, 14, 11, 10, 10, 10, 10, 10, 11, 16, 11, 10])
    values = [22, 24, 29, 24, 22, 22, 22, 22, 22, 24, 27, 24, 22]
    right = bars(values if relationship == "POSITIVE" else [60-v for v in values])
    lane = left if crossed_side == "primary" else right
    field = "low" if crossed_side == "comparison" and relationship == "INVERSE" else "high"
    reference = getattr(lane[2], field)
    sign = -1 if field == "low" else 1
    for excess_bps, expected in [(0, 1), (0.25, 1), (1, 0)]:
        lane[6] = lane[6].model_copy(update={field: reference * (1 + sign * excess_bps / 10_000)})
        events = detect_smt(left, right, 2, 60, alignment_bars=0, confirmation_bars=0, relationship=relationship)
        assert len([e for e in events if e["direction"] == "bearish"]) == expected


def test_smt_api_records_bullish_swing_evidence(client):
    primary = bars([30, 29, 25, 29, 30, 29, 23, 29, 30])
    other = bars([40, 39, 35, 39, 40, 39, 36, 39, 40])
    body = {"period": 2, "timeframe": "M1", "alignment_bars": 0, "confirmation_bars": 0,
            "primary": [bar.model_dump() for bar in primary],
            "comparison": [bar.model_dump() for bar in other]}
    response = client.post("/api/indicators/smt", json=body)
    assert response.status_code == 200
    assert response.json()["version"] == 2
    event, = response.json()["events"]
    assert event["direction"] == "bullish"
    assert event["primary"]["current"]["price"] == 22
    assert event["comparison"]["current"]["price"] == 35


@pytest.mark.parametrize("direction", ["bearish", "bullish"])
def test_either_instrument_can_lead(direction):
    first = bars([10, 11, 14, 11, 10, 11, 16, 11, 10])
    second = bars([22, 24, 29, 24, 22, 24, 27, 24, 22])
    if direction == "bullish":
        first = bars([100 - bar.close for bar in first])
        second = bars([100 - bar.close for bar in second])
    for primary, comparison, leader in [(first, second, "primary"), (second, first, "comparison")]:
        event, = detect_smt(primary, comparison, 2, 60, alignment_bars=0, confirmation_bars=0)
        assert (event["direction"], event["leader"]) == (direction, leader)


def test_default_timing_keeps_confirmation_out_of_earlier_prefixes():
    first = bars([10, 11, 12, 16, 12, 11, 10, 11, 12, 18, 12, 11, 10, 11, 12, 10, 9])
    second = bars([30, 31, 32, 36, 32, 31, 30, 31, 32, 35, 32, 31, 30, 31, 32, 30, 29])
    assert not detect_smt(first[:14], second[:14], 3, 60)
    candidate, = detect_smt(first[:15], second[:15], 3, 60)
    assert candidate["status"] == "SMT_CANDIDATE"
    assert candidate["confirmed_at"] is None
    confirmed, = detect_smt(first[:16], second[:16], 3, 60)
    assert confirmed["status"] == "SMT_CONFIRMED"
    assert confirmed["confirmed_at"] == 16 * 60
    assert confirmed["confirmed_at"] == confirmed["primary"]["current"]["time"] + 7 * 60
    assert confirmed == detect_smt(first, second, 3, 60)[0]
    timing = confirmation_timing(confirmed, {"period": 3, "alignment_bars": 2, "confirmation_bars": 1})
    assert timing["all_pivots_confirmed_at"] == 13 * 60
    assert timing["matching_wait_seconds"] == 120
    assert timing["confirmation_wait_seconds"] == 60


def test_unverified_smt_cannot_write_or_alert(client):
    first = [10, 11, 14, 11, 10, 11, 16, 11, 10, 11, 12]
    second = [22, 24, 29, 24, 22, 24, 27, 24, 22, 24, 31]
    original = {
        "period": 2, "timeframe": "M1", "alignment_bars": 0, "confirmation_bars": 1, "alert_after": 540,
        "primary_feed": {"source": "MT5", "symbol": "EURUSD", "feed_id": "mt5:example", "price_basis": "BID"},
        "comparison_feed": {"source": "MT5", "symbol": "GBPUSD", "feed_id": "mt5:example", "price_basis": "BID"},
    }

    def request(left, right, **changes):
        return client.post("/api/indicators/smt", json={
            **original, "primary": [bar.model_dump() for bar in bars(left)],
            "comparison": [bar.model_dump() for bar in bars(right)], **changes,
        })

    assert request(first[:10], second[:10], replay=True).json()["alerts"] == []
    assert client.get("/api/indicators/smt/history").json() == []
    preview = request(first[:10], second[:10]).json()
    assert preview["authority"] == "CLIENT_SUPPLIED_UNVERIFIED"
    assert preview["events"][0]["confirmed_at"] == 600 and preview["alerts"] == []
    assert client.get("/api/indicators/smt/history").json() == []
    incompatible = {**original["comparison_feed"], "price_basis": "LAST_TRADE"}
    assert request(first, second, comparison_feed=incompatible).status_code == 422


def test_saved_smt_history_survives_source_mismatch_without_reusing_old_evidence(client):
    from research_backend.app.storage import write_partition

    first = [bar.model_dump() for bar in bars([10, 11, 14, 11, 10, 11, 16, 11, 10, 11])]
    second = [bar.model_dump() for bar in bars([22, 24, 29, 24, 22, 24, 27, 24, 22, 24])]
    request = {"period": 2, "timeframe": "M1", "alignment_bars": 0, "primary": first, "comparison": second}
    for key, symbol, series in [("primary_feed", "EURUSD", first), ("comparison_feed", "GBPUSD", second)]:
        saved = write_partition("MT5", "test", symbol, "candles", "M1", "BID", series)
        request[key] = {"source": "MT5_SAVED", "symbol": symbol, "feed_id": "test",
                        "price_basis": "BID", "dataset_id": saved["id"]}
    endpoint = "/api/indicators/smt"
    history = endpoint + "/history"
    verified = client.post(endpoint, json=request).json()
    assert verified["authority"] == "VERIFIED_SAVED_DATASET"
    assert verified["events"][0]["confirmed_at"] == 600
    ledger = client.get(history).json()
    assert len(ledger) == 2
    assert all(row["provenance"]["primary"]["sha256"] for row in ledger)
    corrected = [dict(row) for row in first]
    corrected[6]["high"] = 18
    mismatch = client.post(endpoint, json={**request, "primary": corrected})
    assert mismatch.status_code == 409 and "SOURCE_MISMATCH" in mismatch.json()["detail"]
    assert client.get(history).json() == ledger
    saved = write_partition("MT5", "test", "EURUSD", "candles", "M1", "BID", corrected)
    request["primary_feed"]["dataset_id"] = saved["id"]
    updated = client.post(endpoint, json={**request, "primary": corrected}).json()
    assert updated["events"][0]["primary"]["current"]["price"] == 18
    assert len(client.get(history).json()) == 4

@pytest.mark.parametrize("symbols", [("EURUSD", "GBPUSD"), ("EURUSD", "USDJPY"), ("GBPUSD", "USDJPY"), ("AUDCAD", "CNHJPY")])
@pytest.mark.parametrize("reverse", [False, True])
def test_default_daily_pair_skips_closures_and_resets_on_missing_trading_day(reverse, symbols):
    from datetime import UTC, datetime, timedelta
    from research_backend.app.indicator_routes import SmtCalculation, smt, live_smt_coverage
    from research_backend.app.smt import mt5_daily_closed

    day = 86400
    dates = [datetime(2025, 12, 15, tzinfo=UTC) + timedelta(days=i) for i in range(22)]
    times = [int(d.timestamp()) for d in dates if d.weekday() < 5 and (d.month, d.day) not in {(12, 25), (1, 1)}]
    def lane(values):
        return [b.model_copy(update={"time": t}) for b, t in zip(bars(values), times)]
    first = lane([10,11,12,16,12,11,10,11,12,18,12,11,10,11])
    peer_values = [30,31,32,36,32,31,30,31,32,35,32,31,30,31]
    inverse = symbols[1] == "USDJPY"
    second = lane([60-v for v in peer_values] if inverse else peer_values)
    def run(a, b):
        feeds = [dict(symbol=symbol, source="MT5", feed_id="mt5:MetaQuotes-Demo", price_basis="BID")
                 for symbol in symbols]
        if reverse:
            a, b = b, a
            feeds.reverse()
        req = SmtCalculation(timeframe="D1", primary=a, comparison=b, primary_feed=feeds[0],
                             comparison_feed=feeds[1], replay=True, alignment_bars=0)
        return smt(req)["events"]
    e, = run(first, second)
    assert e["relationship"] == ("INVERSE" if inverse else "POSITIVE")
    if inverse:
        assert e["direction"] == ("bullish" if reverse else "bearish")
        assert e["pivot_fields"]["comparison"] == ("high" if reverse else "low")
        laggard = e["primary" if reverse else "comparison"]
        assert (laggard["previous"]["price"], laggard["current"]["price"]) == (23, 24)
    assert e["leader"] == ("comparison" if reverse else "primary")
    assert e["confirmation_bar_time"] == times[13]
    assert run(first[:-1], second[:-1])[0]["status"] == "SMT_CANDIDATE"
    for index in (5, 8, 12):
        cut = first[:index] + first[index+1:]
        assert not run(cut, second)
        assert not run(cut, second[:index] + second[index+1:])
        suffix, _, coverage = live_smt_coverage(cut, second, day, times[-1]+day, mt5_daily_closed)
        assert coverage["reason"] == "PAIRED_HISTORY_GAP"
        assert suffix[0].time == times[index+1]
    # Later candles cannot confirm a candidate across the missing confirmation day.
    later = times[-1] + day
    left_tail = first[-1].model_copy(update={"time": later})
    right_tail = second[-1].model_copy(update={"time": later})
    for right_lane in (second + [right_tail], second[:-1] + [right_tail]):
        interrupted, = run(first[:-1] + [left_tail], right_lane)
        assert interrupted["confirmed_at"] is None
    # A holiday candle printed on just one leg cannot form or reset a paired swing.
    holiday = int(datetime(2025, 12, 25, tzinfo=UTC).timestamp())
    holiday_bar = second[7].model_copy(update={"time": holiday})
    assert run(first, sorted([*second, holiday_bar], key=lambda b: b.time)) == [e]
    # This broker actually traded on Christmas 2024.
    assert not mt5_daily_closed(int(datetime(2024, 12, 25, tzinfo=UTC).timestamp()))
    friday = first[4].time
    assert live_smt_coverage(first[:5], second[:5], day, friday+3*day, mt5_daily_closed)[2]["status"] == "CONTIGUOUS"
    assert live_smt_coverage(first[:5], second[:5], day, friday+4*day, mt5_daily_closed)[2]["reason"] == "PAIRED_TAIL_UNAVAILABLE"

def test_daily_forex_calendar_uses_contract_metadata_and_preserves_archive_identity():
    from hashlib import sha256
    from research_backend.app.indicator_routes import smt_calendar
    from research_backend.app.smt import forex_daily_closed, mt5_daily_closed

    server = "mt5:MetaQuotes-Demo"
    def feed(symbol, **fields):
        return dict({"symbol": symbol, "source": "MT5", "feed_id": server}, **fields)

    alias = feed("broker_alias", is_forex=True)
    assert smt_calendar("D1", alias, feed("USDJPY.a")) is mt5_daily_closed
    assert smt_calendar("D1", alias, feed("EURUSD", is_forex=False)) is None
    for instrument in ("XAUEUR", "XAGUSD", "BTCUSD", "USTEC"):
        assert smt_calendar("D1", alias, feed(instrument)) is None
    other = {"feed_id": "mt5:another-broker"}
    assert smt_calendar("D1", feed("AUDJPY", **other), feed("USDKRW", **other)) is forex_daily_closed
    assert smt_calendar("D1", alias, feed("USDKRW", **other)) is None
    archive = {"source": "MT5_SAVED", "feed_id": "mt5-" + sha256(server.encode()).hexdigest()[:12]}
    assert smt_calendar("H1", feed("EURUSD", **archive), feed("USDJPY", **archive)) is None
    assert smt_calendar("D1", feed("EURUSD", **archive), feed("USDJPY", **archive)) is mt5_daily_closed
    assert smt_calendar("D1", feed("BTCUSD", is_forex=True, **archive), feed("USDJPY", **archive)) is None
    assert smt_calendar("D1", alias, feed("USDJPY", source="DEMO")) is None


@pytest.mark.parametrize("relationship", ["POSITIVE", "INVERSE"])
@pytest.mark.parametrize("timeframe", ["M1", "M3", "M5", "M15", "M30", "H1", "H4"])
def test_live_intraday_swing_skips_weekend_and_resets_on_a_missing_candle(relationship, timeframe):
    from datetime import UTC, datetime
    from research_backend.app.indicator_routes import live_smt_coverage, smt_calendar
    from research_backend.app.market import FRAME_MIN

    feeds = [dict(source="MT5", symbol=symbol, is_forex=True, feed_id="mt5:broker")
             for symbol in ("GBPUSD", "AUDJPY")]
    closed = smt_calendar(timeframe, *feeds)
    step = FRAME_MIN[timeframe] * 60
    saturday = int(datetime(2026, 11, 28, tzinfo=UTC).timestamp())
    monday = saturday + 2 * 86400
    times = [saturday - i * step for i in range(6, 0, -1)] + [monday + i * step for i in range(8)]
    def lane(values):
        return [bar.model_copy(update={"time": t}) for bar, t in zip(bars(values), times)]
    first = lane([10,11,12,16,12,11,10,11,12,18,12,11,10,11])
    prices = [30,31,32,36,32,31,30,31,32,35,32,31,30,31]
    second = lane(prices if relationship == "POSITIVE" else [60-v for v in prices])

    def calculate(a, b):
        left, right, coverage = live_smt_coverage(a, b, step, times[-1]+step, closed)
        events = detect_smt(left, right, 3, step, alignment_bars=0, relationship=relationship, closed=closed)
        return coverage, events

    coverage, events = calculate(first, second)
    assert coverage["status"] == "CONTIGUOUS"
    event, = events
    assert event["primary"]["previous"]["confirmed_at"] == times[6] + step
    assert event["confirmed_at"] == times[-1] + step
    for missing in (5, 6, 8):  # Friday close, Monday open, Monday intraday.
        left = first[:missing] + first[missing+1:]
        for right in (second, second[:missing] + second[missing+1:]):
            coverage, events = calculate(left, right)
            assert coverage["reason"] == "PAIRED_HISTORY_GAP"
            assert coverage["paired_contiguous_from"] == times[missing+1]
            assert events == []


def test_eurusd_usdjpy_default_drops_same_side_high_marking():
    from research_backend.app.indicator_routes import SmtCalculation, smt
    left = bars([10, 11, 14, 11, 10, 11, 16, 11, 10, 11])
    right = bars([22, 24, 29, 24, 22, 24, 27, 24, 22, 24])
    feeds = [dict(source="MT5", feed_id="mt5:broker", price_basis="BID", symbol=s)
             for s in ("EURUSD.a", "USDJPY.a")]
    req = SmtCalculation(primary=left, comparison=right, primary_feed=feeds[0], comparison_feed=feeds[1],
                         period=2, alignment_bars=0, timeframe="M1", replay=True)
    assert smt(req)["events"] == []
    same_side, = smt(req.model_copy(update={"relationship": "POSITIVE"}))["events"]
    assert same_side["status"] == "SMT_CONFIRMED"
    assert same_side["pivot_fields"] == {"primary": "high", "comparison": "high"}

@pytest.mark.parametrize("left,right,expected", [
    ("GBPAUD", "GBPCAD", "POSITIVE"), ("EURCHF", "AUDCHF", "POSITIVE"),
    ("EURGBP", "GBPCAD", "INVERSE"), ("CADCHF", "EURCAD", "INVERSE"),
    ("EURUSD", "USDEUR", "INVERSE"), ("EURGBP", "AUDJPY", "POSITIVE"),
])
def test_mt5_relationship_uses_shared_currency_side(left, right, expected):
    from research_backend.app.smt import default_relationship
    for source in ("MT5", "MT5_SAVED"):
        a, b = [dict(source=source, symbol=name + ".a") for name in (left, right)]
        assert default_relationship(a, b) == default_relationship(b, a) == expected


def test_live_relationship_uses_contract_currencies_and_respects_explicit_rules():
    from research_backend.app.indicator_routes import rule_parameters, SmtRules
    from research_backend.app.smt import default_relationship
    a = dict(source="MT5", symbol="alias-one", is_forex=True, forex_currencies=("GBP", "USD"))
    b = dict(source="MT5", symbol="alias-two", is_forex=True, forex_currencies=("USD", "JPY"))
    rules = SmtRules(timeframe="M1")
    assert rule_parameters(rules, default_relationship(a, b))["relationship"] == "INVERSE"
    assert rule_parameters(rules.model_copy(update={"relationship": "POSITIVE"}), default_relationship(a, b)).get("relationship", "POSITIVE") == "POSITIVE"
    assert rule_parameters(rules, default_relationship(dict(a, is_forex=False), b)).get("relationship", "POSITIVE") == "POSITIVE"

@pytest.mark.parametrize("override,expected", [(None, "POSITIVE"), ("INVERSE", "INVERSE"), ("POSITIVE", "POSITIVE")])
def test_relationship_summary_with_no_shared_currency_or_events(client, override, expected):
    feeds = [dict(source="MT5", symbol=s, feed_id="mt5:broker", price_basis="BID") for s in ("GBPUSD", "AUDJPY")]
    response = client.post("/api/indicators/smt", json=dict(timeframe="D1", primary=[], comparison=[],
                           primary_feed=feeds[0], comparison_feed=feeds[1], relationship=override, replay=True))
    assert response.status_code == 200
    assert response.json()["comparison_relationship"] == {
        "effective": expected, "automatic": "POSITIVE", "reason": "The pairs have no shared currency."}
