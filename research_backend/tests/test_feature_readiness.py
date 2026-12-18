"""Synthetic fixed-point snapshots only. No API lifespan, terminal, or account."""
from copy import deepcopy
import json

import pytest

from research_backend.app.markets import feature_projection
from research_backend.app.markets.feature_readiness import evaluate, required_minutes

M = 60_000
MIDNIGHT = 20_000 * 1440 * M
AT = MIDNIGHT + 6 * M + 20_000
OPEN = MIDNIGHT + (3 * 60 + 45) * M
SOURCE = "f" * 64


def minute(start, price):
    def book(p):
        return dict(open=p, high=p+5, low=p-2, close=p+1)
    return dict(start_ms=start, end_ms=start+M, count=4, closed=True, gap=False, reason=None,
                late=False, revised=False, source_id=SOURCE, bid=book(price), ask=book(price+3))


def point(identity="a", symbol="EURUSD", venue="FX", *, at=AT, session=MIDNIGHT-60*M, count=6):
    current = at // M * M
    return dict(identity=identity*64, symbol=symbol, venue=venue, active=True, status="OPEN",
                session_start_ms=session, capture_start_ms=0, source_id=SOURCE, expected_source_id=SOURCE,
                seq=1000, quote_seq=1000, cursor=at, observed_ms=at-500, received_ms=at-25, published_ms=at,
                bid=501, ask=505, last_gap_seq=0, gaps=[], gaps_truncated=False,
                bars=[minute(current-(count-i)*M, 100+i) for i in range(count)])


def assess(p, *peers, at=AT, frame="M3", lookback=2):
    return evaluate(p, list(peers), at_ms=at, frame=frame, lookback=lookback)


def blocked(result, *codes):
    assert result["ready"] is result["order_authority"] is False
    assert result["features"] is None
    assert set(codes) <= set(result["reasons"])


def test_four_symbols_closed_only_half_up_no_metadata_or_forming_bar_leakage():
    p = point()
    p["bars"][0].update(revised=True, late=True)
    p["bars"][0]["bid"]["private"] = SOURCE
    p["bars"].append(minute(AT//M*M, 888888))
    old = deepcopy(p)
    result = assess(p, point("b", "GBPUSD"), point("c", "USDJPY"), point("d", "NZDUSD"))
    assert result["ready"] and not result["order_authority"]
    assert all(s["ready"] and s["available_bars"] == 2 for s in [result["primary"], *result["peers"]])
    assert result["primary"]["age_ms"] == 500 and result["primary"]["receipt_lag_ms"] == 475
    assert result["bars"][0] == dict(
        start_ms=MIDNIGHT, end_ms=MIDNIGHT+3*M, count=12, closed=True, late=True, revised=True,
        bid=dict(open=100, high=107, low=98, close=103), ask=dict(open=103, high=110, low=101, close=106))
    assert result["bars"][1]["end_ms"] == result["primary"]["last_close_ms"] == MIDNIGHT+6*M
    assert result["features"] == dict(bid_sma=105, ask_sma=108, bid_change=3, ask_change=3, spread=4)
    assert all(text not in json.dumps(result) for text in ("source_id", SOURCE, "private", "888888"))
    assert p == old


def test_missing_duplicate_or_unready_peer_never_yields_features():
    blocked(assess(None, None), "PRIMARY_MISSING", "PEER_MISSING")
    blocked(assess(point(), point()), "PEER_DUPLICATE")
    empty = point("b", "GBPUSD")
    empty.update(observed_ms=None, quote_seq=0, status="WAITING_FOR_SOURCE", active=False, bars=[])
    result = assess(point(), None, empty)
    blocked(result, "PEER_MISSING", "PEER_TRANSPORT_DEGRADED", "PEER_WAITING_FOR_SOURCE",
            "PEER_NO_QUOTE", "PEER_WARMUP")
    assert result["primary"]["ready"] and result["peers"][0]["available_bars"] == 0
    assert assess(None)["primary"]["status"] == "MISSING"


@pytest.mark.parametrize("edits, code", [
    (dict(active=False), "TRANSPORT_DEGRADED"),
    (dict(status="OUTSIDE_SESSION"), "OUTSIDE_SESSION"),
    (dict(observed_ms=AT-10001), "STALE"),
    (dict(observed_ms=AT-10026), "LATE_RECEIPT"),
    (dict(received_ms=AT-501), "CLOCK_INVALID"),
    (dict(published_ms=AT+1), "CLOCK_INVALID"),
    (dict(cursor=AT+1), "CLOCK_INVALID"),
    (dict(quote_seq=1001), "INVALID_SEQUENCE"),
    (dict(capture_start_ms=AT+1), "CLOCK_INVALID"),
    (dict(bid=506), "INVALID_BOOK"),
    (dict(ask=10**12+1), "INVALID_BOOK"),
    (dict(ask=505.0), "INVALID_BOOK"),
    (dict(source_id=None), "OFF_SOURCE"),
    (dict(expected_source_id="e"*64), "OFF_SOURCE"),
    (dict(cursor=MIDNIGHT+6*M+1999), "WAIT_OVERLAP"),
    (dict(last_gap_seq=1000, quote_seq=999), "GAP"),
    (dict(gaps_truncated=True), "GAPS_TRUNCATED"),
])
def test_quote_and_transport_guards_apply_to_primary_and_peer(edits, code):
    bad = point("b", "GBPUSD") | edits
    blocked(assess(bad), code)
    blocked(assess(point(), bad), "PEER_" + code)


def test_exact_stale_threshold_and_late_cross_minute_receipt():
    assert assess(point() | dict(observed_ms=AT-10000))["ready"]
    at = MIDNIGHT+6*M+3000
    late = point(at=at) | dict(observed_ms=at-3100)
    blocked(assess(late, at=at), "LATE_RECEIPT", "WAIT_QUOTE")


@pytest.mark.parametrize("issue, code", [
    (dict(source_id="e"*64), "OFF_SOURCE"),
    (dict(gap=True), "GAP"),
    (dict(closed=False, reason="WAIT_OVERLAP"), "WAIT_OVERLAP"),
    (dict(closed=False, reason="WAIT_QUOTE"), "WAIT_QUOTE"),
    (dict(closed=False), "NOT_CLOSED"),
    (dict(start_ms=MIDNIGHT+1), "MISALIGNED"),
    (dict(end_ms=MIDNIGHT+1), "MISALIGNED"),
    (dict(count=True), "INVALID_BAR"),
    (dict(count=2**53-1), "INVALID_BAR"),
    (dict(bid=dict(open=100, high=101, low=99, close=102)), "INVALID_BAR"),
    (dict(ask=dict(open=99, high=107, low=97, close=101)), "INVALID_BAR"),
])
def test_no_filling_a_hole_with_partial_crossed_or_unconfirmed_prices(issue, code):
    p = point()
    p["bars"][0].update(issue)
    result = assess(p)
    blocked(result, code, "WARMUP")
    assert result["primary"]["available_bars"] == 1


def test_only_trailing_consecutive_bars_count_as_warmup():
    p = point(count=9)
    del p["bars"][-1]
    result = assess(point("b", "GBPUSD"), p)
    blocked(result, "PEER_MISSING_BAR", "PEER_MISALIGNED", "PEER_WARMUP")
    assert result["peers"][0]["last_close_ms"] is None
    p["bars"].append(deepcopy(p["bars"][-1]))
    blocked(assess(p), "MISALIGNED")


def test_gap_bounds_and_partial_minute_gap_after_latest_closed_frame():
    expired = dict(start_ms=MIDNIGHT-M, end_ms=MIDNIGHT)
    assert assess(point() | dict(gaps=[expired]))["ready"]
    current = dict(start_ms=AT-300, end_ms=AT)
    blocked(assess(point() | dict(gaps=[current])), "GAP")
    blocked(assess(point() | dict(gaps=[dict(observed_ms=MIDNIGHT-100, received_ms=AT-1)])), "GAP")


def test_quiet_fx_poll_cannot_refresh_an_aging_quote_or_supply_a_missing_minute():
    p = point()
    quiet = dict(identity=p["identity"], kind="GAP", reason="NO_TICKS", observed_ms=AT-500,
                 received_ms=AT, seq=1001, start_ms=AT-500, end_ms=AT)
    changes, p["gaps"] = feature_projection.split([quiet], AT, {})
    p["seq"] = quiet["seq"]
    assert not changes and assess(p)["ready"]
    blocked(assess(p, at=AT+10_000), "STALE")
    p["bars"].pop()
    blocked(assess(p), "MISSING_BAR")


def test_fx_utc_midnight_is_contiguous_but_weekly_reopen_resets_warmup():
    at = MIDNIGHT+20_000
    p = point(at=at)
    assert assess(p, at=at)["bars"][0]["start_ms"] == MIDNIGHT-6*M
    p["session_start_ms"] = MIDNIGHT
    result = assess(p, at=at)
    blocked(result, "WARMUP")
    assert result["bars"] == [] and "MISSING_BAR" not in result["reasons"]


@pytest.mark.parametrize("venue", ["NSE", "BSE"])
def test_cash_reset_at_break_preserves_exchange_anchor_across_late_join(venue):
    at = OPEN+128*M+12_000
    p = point("a", "ABC", venue, session=OPEN, at=at, count=128)
    result = assess(p, at=at, frame="H1")
    assert result["ready"] and result["bars"][0]["start_ms"] == OPEN
    p["capture_start_ms"] = OPEN+1
    result = assess(p, at=at, frame="H1")
    blocked(result, "WARMUP")
    assert [b["start_ms"] for b in result["bars"]] == [OPEN+60*M]
    p["session_start_ms"] = OPEN+65*M
    result = assess(p, at=at, frame="H1")
    blocked(result, "WARMUP")
    assert [b["start_ms"] for b in result["bars"]] == [OPEN+65*M]


def test_complete_but_different_hourly_grids_cannot_be_joined():
    at = OPEN+130*M+8000
    fx = point(at=at, count=180)
    cash = point("b", "XYZ", "NSE", session=OPEN, at=at, count=130)
    assert assess(fx, at=at, frame="H1")["ready"]
    assert assess(cash, at=at, frame="H1")["ready"]
    result = assess(fx, cash, at=at, frame="H1")
    blocked(result, "PEER_MISALIGNED")
    assert not result["peers"][0]["ready"]


def test_bounded_history_and_selection():
    assert required_minutes("H4", 41) == 10_080
    assert required_minutes("M1", 200) == 201
    assert assess(point(), frame="M1", lookback=1)["features"]["bid_change"] == 0
    for frame, count in [("H4", 42), ("M1", 201), ("M5", 0), ("M5", True), ("H2", 1)]:
        with pytest.raises(ValueError):
            required_minutes(frame, count)
    with pytest.raises(ValueError):
        assess(None, None, None, None, None)
    with pytest.raises(ValueError):
        assess(point(), at=-1)
