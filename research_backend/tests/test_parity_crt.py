"""Synthetic proof of the selected CRT branches. No scanner or network client."""
from dataclasses import replace
from datetime import date
import json

import pytest

from research_backend.app import parity_crt as parity, parity_crt_cases as cases
from research_backend.app import parity_crt_stream, strategy_compat_fx
from research_backend.app.markets.contracts import digest

OPEN = 1767787200000  # 2026-01-07 07:00 New York
HOUR = 3_600_000
PARENT = OPEN+2*HOUR
RETEST = PARENT+1_800_000


@pytest.fixture(scope="module")
def rows():
    result = parity.verify()
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    return result


def test_registered_studies_and_sealed_inputs(rows):
    refs = {r["source_ref"] for r in strategy_compat_fx._crt()}
    covered = {r["ref"] for r in rows}
    assert refs - covered == parity.EXCLUSIONS.keys() == {"crt/forward"}
    assert covered < refs
    assert len(set((r["ref"], r["case"]) for r in rows)) == len(rows)
    assert digest([r["inputs"] for r in rows]) == "743a82f31111577fafbe4baf6f73058bd7964d322d88e2f4491b9bed9d4abdf5"
    for row in rows:
        expected = row["history"]
        assert expected == row["stream"], row["case"]
        assert expected["scale"] == 100000
        if expected["fill_ms"] is None:
            assert expected["price"] is expected["exit_ms"] is None
        else:
            assert expected["price"] == expected["proposal"]
            assert expected["decision_ms"] < expected["fill_ms"] <= expected["exit_ms"]


def test_frozen_qualification_and_execution_clocks(rows):
    # Compare fixed expectations as well as adapter equality. An equal regression
    # on both paths must not be mistaken for evidence that the rule still works.
    assert [(r["ref"][4:], h["decision"], h["reason"], h["decision_ms"], h["price"], h["fill_ms"])
            for r in rows for h in [r["history"]]] == [
        ("phase1", "BUY", "TARGET", PARENT+900000, 101050, RETEST),
        ("phase1", "SELL", "TARGET", PARENT+900000, 101350, RETEST),
        ("phase1", "WAIT", "NO_SETUP", PARENT, None, None),
        ("phase2", "BUY", "TARGET", RETEST, 101080, RETEST+1),
        ("phase2", "BUY", "EXPIRED", RETEST, None, None),
        ("phase3", "BUY", "TARGET", PARENT+1260000, 101120, RETEST),
        ("phase3", "WAIT", "PEER_GAP", PARENT+900000, None, None),
        ("combined", "BUY", "TARGET", PARENT+1440000, 101150, PARENT+1440100),
        ("sessions", "BUY", "TARGET", OPEN+3*HOUR+120000, 101160, OPEN+3*HOUR+120001),
        ("phase7", "BUY", "TARGET", OPEN+HOUR, 101200, OPEN+HOUR+1),
        ("phase7", "WAIT", "DATA_GAP", OPEN+4*HOUR, None, None),
        ("ny-close", "BUY", "TARGET", OPEN+300000, 101500, OPEN+300001),
        ("ny-intrabar", "BUY", "TARGET", OPEN+1, 101500, OPEN+2),
        ("ny-intrabar", "WAIT", "LEVEL_PASSED", OPEN+1, None, None),
        ("ny-close", "BUY", "EXPIRED", OPEN+300000, None, None),
        ("ny-close", "WAIT", "NO_BREAK", OPEN+4*HOUR, None, None),
        ("ny-intrabar", "BUY", "TIME", OPEN+HOUR+2, 101500, OPEN+HOUR+60000),
    ]
    assert rows[1]["history"]["exit_price"] == 100850
    assert rows[4]["history"]["proposal"] == 101080
    assert rows[-1]["history"]["exit_ms"] == OPEN+10*HOUR-300000


@pytest.mark.parametrize("ref", ["crt/phase3", "crt/combined"])
def test_future_peer_gap_reversal_cannot_rewrite_a_decision(ref):
    w = cases.parent()
    expected = parity.compare(ref, w, case="control")
    # Peer now also takes the low, but only after confirmation. Never use that
    # move to suppress a previously admitted primary setup.
    changed = tuple((ms, 99000, 99001) if ms >= PARENT+900000 else (ms, bid, ask)
                    for ms, bid, ask in w.peer)
    later = parity.compare(ref, replace(w, peer=changed), case="late peer low")
    assert expected["inputs"] != later["inputs"]
    assert later["history"] == later["stream"] == expected["history"]
    early = tuple((ms, 99000, 99001) if ms >= PARENT-7200000 else (ms, bid, ask)
                  for ms, bid, ask in w.peer)
    result = parity.compare(ref, replace(w, peer=early), case="peer already swept")
    assert result["history"] == result["stream"]
    assert result["history"]["reason"] == "NO_PRIOR_SMT"


def test_bid_touch_without_executable_ask_cannot_fill():
    window = cases.parent()
    wide = tuple((ms, bid, 102000) if RETEST <= ms < RETEST+3 else (ms, bid, ask)
                 for ms, bid, ask in window.quotes)
    row = parity.compare("crt/phase2", replace(window, quotes=wide), case="spread")
    assert row["history"] == row["stream"]
    assert row["history"]["reason"] == "CANCELLED"
    assert row["history"]["proposal"] == 101080 and row["history"]["price"] is None


def test_executable_tick_clock_moves_but_not_the_price_bars():
    window = cases.new_york()
    shifted = tuple((ms+75 if OPEN <= ms < OPEN+100 else ms, bid, ask) for ms, bid, ask in window.quotes)
    for mode, decision, fill in [("close", OPEN+300000, OPEN+300001), ("intrabar", OPEN+76, OPEN+77)]:
        row = parity.compare("crt/ny-"+mode, replace(window, quotes=shifted), case="delayed ticks")
        assert row["history"] == row["stream"]
        assert (row["stream"]["decision_ms"], row["stream"]["fill_ms"]) == (decision, fill)


def test_missing_daily_gate_and_invalid_or_ambiguous_inputs():
    window = cases.new_york(require_daily=True)
    missing = parity.compare("crt/ny-close", replace(window, previous=None), case="previous missing")
    assert missing["history"] == missing["stream"]
    assert missing["history"]["reason"] == "MISSING_PREVIOUS_DAY"
    for invalid in [
        replace(window, previous=replace(window.previous,t=OPEN//1000)),
        replace(window, previous=replace(window.previous,t=window.previous.t-86400)),
        replace(window, previous=replace(window.previous,h=window.previous.l)),
        replace(window, previous=replace(window.previous,v=False)),
        replace(window, previous=replace(window.previous,c=float(window.previous.c))),
        replace(window, quotes=()),
        replace(window, quotes=window.quotes[4:]),
        replace(window, quotes=window.quotes[::-1]),
        replace(window, quotes=((window.quotes[0][0], 112, 111),)+window.quotes[1:]),
        replace(window, smt_reference="session", first_hour=6),
    ]:
        with pytest.raises(ValueError):
            parity.compare("crt/ny-intrabar", invalid, case="invalid")
    with pytest.raises(ValueError, match="Unsupported CRT"):
        parity.compare("crt/forward", window, case="unregistered")


def test_monday_history_skips_weekend_across_dst():
    day = date(2026, 3, 9)
    previous = replace(cases.new_york().previous, t=parity.stamp(date(2026, 3, 5), 17))
    parity._check_previous(previous, day)
    with pytest.raises(ValueError, match="previous FX session"):
        parity._check_previous(replace(previous, t=previous.t+86400), day)


def test_stream_path_is_independent_of_the_historical_fill_and_batch_aggregator(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Historical calculation reached in streamed replay")
    monkeypatch.setattr(parity.crt, "execute", forbidden)
    monkeypatch.setattr(parity.batch, "build_bars", forbidden)
    monkeypatch.setattr(parity.crt_confluence, "compare", forbidden)
    monkeypatch.setattr(parity.crt_sessions, "session_trade", forbidden)
    for ref, window in [("crt/phase1", cases.parent()), ("crt/combined", cases.parent()),
                        ("crt/sessions", cases.session())]:
        raw = parity_crt_stream.replay(ref, window, parity._window(ref, window), None)
        assert raw["status"] == "target"
