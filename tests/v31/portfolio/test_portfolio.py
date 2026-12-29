"""Synthetic FX units, independent clocks and isolated branches."""
from dataclasses import replace

import pytest

from research_backend.app.replay.clock import Access, Decision, Quote, Tick
from research_backend.app.replay.opportunities import Parent
from research_backend.app.replay.portfolio import Event, Limits, simulate

ACCESS = Access("s", 0, 2_000_000, True, True, "g", 0, 2_000_000, 2_000_000, True, True, 10_000)
LIMITS = Limits(10_000, 1, 1000, 1000, 1000, 4, 0)
X = Parent("x", "X", 0, "BUY", 990, 1010, True, "sx")
Y = Parent("y", "Y", 300_000, "BUY", 990, 1010, True, "sy")


def event(ms, symbol="X", bid=1000, **changes):
    tick = Tick(ms, 2)
    quote = None if bid is None else Quote(f"{symbol}-{ms}", ms, ms, Tick(ms, 1), bid, bid+2, 1000, 1000, True)
    return replace(Event(symbol, tick, quote, ACCESS), **changes)


def test_one_slot_reversal_replays_the_whole_portfolio():
    tape = (event(100), event(350), event(300_100, "Y"), event(300_350, "Y"),
            event(600_000, bid=903), event(900_000, "Y", 794))

    def select(parent, tick):
        return Decision("DENIED", "SKIP") if parent == X else Decision("PROVEN", "PASS")

    base = simulate((X, Y), tape, LIMITS)
    reviewed = simulate((X, Y), tape, LIMITS, review=select)
    assert [r.reason for r in base.results] == ["STOP", "SLOTS"]
    assert [r.net_cents for r in base.results] == [-109, 0]
    assert [r.reason for r in reviewed.results] == ["SKIP", "STOP"]
    assert [r.net_cents for r in reviewed.results] == [0, -218]
    assert base.cash_cents == 9891 and reviewed.cash_cents == 9782
    assert base == simulate((Y, X), tuple(reversed(tape)), LIMITS)
    assert base.peak_holds == reviewed.peak_holds == 1


@pytest.mark.parametrize(("side", "exit_bid", "trigger", "price_in", "price_out", "net"), [
    ("BUY", 903, "STOP", 1003, 902, -109), ("BUY", 1303, "TARGET", 1003, 1302, 291),
    ("SELL", 1097, "STOP", 999, 1100, -109), ("SELL", 697, "TARGET", 999, 700, 291),
])
def test_executable_sides_at_equality_and_fee_reconciliation(side, exit_bid, trigger, price_in, price_out, net):
    tape = (event(100), event(350), event(400, bid=exit_bid))
    report = simulate((replace(X, side=side),), tape, LIMITS)
    result, = report.results
    assert (result.reason, result.entry_price, result.exit_price) == (trigger, price_in, price_out)
    assert result.fees_cents == 8 and result.net_cents == net and result.gross_cents == net+8
    assert result.requested_ms == result.exit_ms == result.posted_ms == 400
    assert [p.held_cents for p in report.postings] == [109, 105, 0]
    assert [p.cash_cents for p in report.postings] == [10_000, 9996, 10_000+net]
    assert report.cash_cents == LIMITS.capital_cents + net


@pytest.mark.parametrize("delta", [1, 2])
@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_first_executable_quote_rejects_even_one_point_more_risk(delta, side):
    drift = delta if side == "BUY" else -delta
    report = simulate((replace(X, side=side),), (event(100), event(350, bid=1000+drift), event(400)), LIMITS)
    assert report.results[0].reason == "RISK_INCREASE"
    assert report.results[0].net_cents == 0 and report.cash_cents == LIMITS.capital_cents
    assert [p.action for p in report.postings] == ["RESERVED", "CANCELLED"]


@pytest.mark.parametrize(("field", "reason"), [("max_risk_cents", "RISK_LIMIT"), ("loss_limit_cents", "LOSS_LIMIT"),
                                               ("drawdown_limit_cents", "DRAWDOWN")])
def test_modeled_limits_allow_equality_only(field, reason):
    tape = (event(100), event(350), event(400, bid=903))
    low = simulate((X,), tape, replace(LIMITS, **{field: 108}))
    equal = simulate((X,), tape, replace(LIMITS, **{field: 109}))
    assert low.results[0].reason == reason and not low.postings
    assert equal.results[0].reason == "STOP" and equal.drawdown_cents == 109


@pytest.mark.parametrize(("params", "reason"), [
    (dict(attempts=1), "ATTEMPTS"), (dict(cooldown_ms=100_000), "COOLDOWN"),
    (dict(loss_limit_cents=217), "LOSS_LIMIT"), (dict(drawdown_limit_cents=217), "DRAWDOWN"),
])
def test_previous_settlement_affects_next_proposal(params, reason):
    second = replace(X, formation_id="z", close_ms=60_000)
    tape = (event(100), event(350), event(400, bid=903), event(60_100))
    report = simulate((X, second), tape, replace(LIMITS, **params))
    assert [r.reason for r in report.results] == ["STOP", reason]


def test_protection_precedes_increases_and_overlay_cannot_bypass_native_limit():
    tape = (event(100), event(350), event(300_100, bid=903), event(300_100, "Y"), event(300_350, "Y"),
            event(310_000, "Y", 1303))
    report = simulate((X, Y), tape, LIMITS)
    assert [p.action for p in report.postings] == ["RESERVED", "OPEN", "CLOSED", "RESERVED", "OPEN", "CLOSED"]
    simultaneous = replace(Y, close_ms=0)
    tape = (event(100), event(100, "Y"))
    views = []

    def approve(view):
        views.append(view)
        return Decision("PROVEN", "PASS")

    results = simulate((simultaneous, X), tape, LIMITS, overlay=approve).results
    assert [r.reason for r in results] == ["ORDER_EXPIRED", "SLOTS"]
    assert views[-1].revision == 1 and views[-1].pending == ("x",) and views[-1].native_reason == "SLOTS"


def test_review_clock_and_pending_order_are_separate():
    tape = (event(100), event(45_000), event(60_001), event(70_000, bid=1303))
    report = simulate((X,), tape, LIMITS, review=lambda p, e: Decision(
        "DENIED", "WAIT") if e.tick.ms < 45_000 else Decision("PROVEN", "PASS"))
    assert report.results[0].entry_ms == 60_001 and report.postings[0].tick.ms == 45_000
    expired = simulate((X,), (event(45_000), event(75_000)), LIMITS)
    assert expired.results[0].reason == "ORDER_EXPIRED"
    revoked = simulate((X,), (event(45_000), event(60_001, access=replace(ACCESS, consent=False))), LIMITS)
    assert revoked.results[0].reason == "PERMISSION"


def test_unpriced_recovery_uses_new_quote_and_survives_revoked_admission():
    tape = (event(100), event(350), event(400, bid=None, interrupted=True),
            event(600, bid=800, access=replace(ACCESS, consent=False)))
    report = simulate((X,), tape, LIMITS)
    result, = report.results
    assert report.interrupted and result.interrupted and result.reason == "RECOVERY"
    assert result.net_cents == -212 and (result.requested_ms, result.exit_ms) == (400, 600)
    assert report.postings[-2].action == "UNPRICED"
    missing = simulate((X,), tape[:-1], LIMITS)
    assert missing.cash_cents is None and missing.results[0].reason == "UNSETTLED"


def test_missing_delivery_and_quote_path_propagate_without_imputing_cash():
    tape = (event(100), event(350), event(300_100, "Y"), event(300_350, "Y"))
    report = simulate((X, Y), tape, LIMITS, review=lambda p, e: Decision("UNKNOWN", "DELIVERY"))
    assert report.cash_cents is report.peak_holds is report.drawdown_cents is None
    assert all(r.net_cents is None and r.status == r.basis == "unknown" for r in report.results)
    assert report.uncertainty.first == tape[0].tick
    hole = simulate((X, Y), (tape[0], replace(tape[1], complete=False), *tape[2:]), LIMITS)
    assert hole.uncertainty.first.ms == 350 and hole.results[1].net_cents is None
    assert all(r.net_cents is None for r in simulate((X, Y), tape[2:], LIMITS).results)


def test_gap_needs_real_pullback_and_never_reopens_after_breach():
    at_edge = replace(X, away=False)
    assert simulate((at_edge,), (event(100, bid=1010),), LIMITS).results[0].reason == "NO_RETEST"
    tape = (event(100, bid=1011), event(200, bid=1010), event(450, bid=1010), event(500, flatten=True))
    assert simulate((at_edge,), tape, LIMITS).results[0].reason == "TIME"
    assert simulate((X,), (event(10, bid=989), *tape), LIMITS).results[0].reason == "FVG_INVALIDATED"


def test_strict_integer_grid_and_unique_tape():
    with pytest.raises(ValueError):
        replace(LIMITS, slip=1.5)
    with pytest.raises(ValueError):
        simulate((X,), (event(100), event(100)), LIMITS)
