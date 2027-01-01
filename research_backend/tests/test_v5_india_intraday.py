from dataclasses import replace

import pytest
from test_v5_india_identity import snapshot

from research_backend.app.india33.market import Listing, example
from research_backend.app.india33.signals_screen import Bar
from research_backend.app.intraday_views import MINUTE, Frame, Observation, Rules, Tape, compare

START = 1000000
STOCK = Listing("issuer", "NSE_EQ|TEST", "NSE", 1, "sector", "TEST")
RULES = Rules(
    stop_paise=980,
    latency_ms=2,
    fees_paise=3,
    session="fixture",
    opens_ms=START,
    closes_ms=START + 375 * MINUTE,
    generation=1,
)


def tick(ms, ask=1020, delay=3):
    return Observation(quote=example(ms, ask=ask, listing=STOCK), checked_ms=ms + delay, committed=50)


def tape(*, ticks=(), volume=150, index=1005, inside=False):
    frames = []
    for i in range(8):
        close = 1000 if i < 3 or inside and i == 7 else 1010 if i < 6 else 1018
        frames.append(
            Frame(
                stock=Bar(i, 1000, close + 1, 999, close, volume),
                index=Bar(i, 1000, 1006, 999, index, 100),
                known_ms=START + (i + 1) * 5 * MINUTE + 1,
                committed=i + 1,
                prior_volumes=(100,) * 20,
            )
        )
    return Tape(
        snapshot=snapshot(START + 60 * MINUTE, horizon="intraday"),
        listing=STOCK,
        rules=RULES,
        history_known_ms=START - 1,
        frames=tuple(frames),
        observations=ticks,
        continuous=True,
    )


def test_matched_costs_independent_triggers_and_signal_timer():
    entries = (tick(START + 20 * MINUTE + 100, 1013), tick(START + 35 * MINUTE + 100, 1020))
    early, late = entries
    baseline, challenger = compare(tape(ticks=(*entries, tick(START + 50 * MINUTE + 20, 1040))))
    assert baseline.status == challenger.status == "closed"
    assert baseline.config_sha256 == challenger.config_sha256 and baseline.data_sha256 == challenger.data_sha256
    assert baseline.minutes == 30 and challenger.minutes == 15
    assert baseline.signal_ms == START + 35 * MINUTE and baseline.due_ms == START + 50 * MINUTE
    assert challenger.signal_ms == START + 20 * MINUTE and challenger.due_ms == START + 35 * MINUTE
    assert baseline.net_paise == 1039 - 1020 - 3 and challenger.net_paise == 1019 - 1013 - 3
    assert baseline.trigger == challenger.trigger == "timer"
    assert early.checked_ms < late.checked_ms


def test_timing_missing_entry_and_unpriced_exit():
    signal = START + 35 * MINUTE
    entry = tick(signal + 20)
    assert compare(tape())[0].status == "unfilled"
    assert compare(tape(ticks=(tick(signal + 2, delay=10001),)))[0].status == "unavailable"
    assert compare(tape(ticks=(tick(signal + MINUTE),)))[0].status == "unfilled"
    assert compare(tape(ticks=(entry,)))[0].status == "unpriced"
    assert compare(tape(ticks=(entry, tick(signal + 15 * MINUTE + 1))))[0].net_paise is None
    stopped = tape(ticks=(entry,)).model_copy(update=dict(continuous=False))
    assert compare(stopped)[0].status == "unavailable"
    short = tape().model_copy(
        update=dict(
            rules=RULES.model_copy(update=dict(closes_ms=signal + 15 * MINUTE)),
            snapshot=snapshot(signal + 15 * MINUTE, horizon="intraday"),
        )
    )
    assert compare(short)[0].status == "late"


def test_stop_is_not_a_fill_and_no_ask_is_needed_for_protection():
    start = START + 35 * MINUTE
    entry = tick(start + 50)
    stop = tick(start + 1000, 970)
    sale = tick(start + 1100, 950)
    rejected = compare(tape(ticks=(entry, stop)))[0]
    assert rejected.status == "unpriced" and rejected.trigger == "stop"
    sale = sale.model_copy(update=dict(quote=replace(sale.quote, ask=None)))
    closed = compare(tape(ticks=(entry, stop, sale)))[0]
    assert closed.net_paise == 949 - 1020 - 3 and closed.trigger == "stop"
    inside = compare(tape(ticks=(entry, tick(start + 6 * MINUTE)), inside=True))[0]
    assert inside.trigger == "inside"


def test_missing_history_gate_and_late_inputs():
    assert all(r.status == "no-trigger" for r in compare(tape(volume=149)))
    assert all(r.status == "no-trigger" for r in compare(tape(index=1000)))
    data = tape()
    for change in (
        dict(history_known_ms=START),
        dict(frames=data.frames[1:]),
        dict(observations=(tick(START + 61 * MINUTE),)),
        dict(frames=(*data.frames[:-1], data.frames[-1].model_copy(update=dict(committed=101)))),
    ):
        with pytest.raises(ValueError):
            compare(data.model_copy(update=change))
