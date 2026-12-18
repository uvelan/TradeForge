"""Closed-bar examples for Phase 2 entries. Both directions use the same rules."""
from dataclasses import replace

import numpy as np
import pytest

from research_backend.app.crt_entries import (
    KINDS, compare, comparison_summary, formations, structure, zone_steps,
)
from research_backend.app.midnight_market import Bar
from research_backend.app.three_candle_crt import execute


def candle(t, o, h, l, c):
    return Bar(t, o, h, l, c, 1)


def mirror(b):
    return candle(b.t, 300-b.o, 300-b.l, 300-b.h, 300-b.c)


GAP = [candle(0, 105, 106, 100, 101), candle(60, 101, 115, 100, 114),
       candle(120, 114, 117, 111, 115)]


@pytest.mark.parametrize("side", [1, -1])
def test_wick_gap_and_block_require_impulse_and_linked_structure(side):
    bars = GAP if side == 1 else list(map(mirror, GAP))
    gap, = formations(bars, 60, {(60, -side): "BOS"})
    assert gap.kind == "FVG" and gap.side == side
    assert gap.entry == (111 if side == 1 else 189)
    assert list(formations(bars[:2], 60, {})) == []
    _, block = formations(bars, 60, {(60, side): "MSS"})
    assert (block.source, block.structure_time, block.formed) == (0, 120, 180)
    assert block.entry == (106 if side == 1 else 194)
    assert (block.gap_low, block.gap_high) == (gap.lower, gap.upper)
    bars = [bars[0], replace(bars[1], c=bars[1].o), bars[2]]
    assert not list(formations(bars, 60, {(60, side): "BOS"}))


def test_equal_edges_and_previously_used_order_block():
    assert not list(formations([*GAP[:2], replace(GAP[2], l=106)], 60, {}))
    origin = candle(-120, 106, 108, 100, 103)
    leave = candle(-60, 103, 111, 102, 110)
    revisit = candle(0, 104, 106, 103, 105)
    gap, = formations([origin, leave, revisit, *GAP[1:]], 60, {(60, 1): "MSS"})
    assert gap.kind == "FVG"


def test_bos_requires_trending_pivots_and_close():
    highs = [104, 105, 110, 105, 104, 105, 106, 112, 106, 105, 104, 105, 106]
    lows = [98, 97, 96, 92, 97, 98, 99, 100, 101, 99, 95, 100, 101]
    bars = [candle(i,102,h,l,103) for i,(h,l) in enumerate(zip(highs,lows))]
    close = candle(13,104,115,103,113)
    assert structure(bars, close, 1) == "BOS"
    assert structure(list(map(mirror,bars)), mirror(close), -1) == "BOS"
    assert structure(bars, replace(close,c=112), 1) is None
    assert structure(bars+[close], replace(close,t=14), 1) is None


def test_inversion_requires_close_with_observed_cross_and_preserves_bounds():
    wick = candle(180,115,116,104,106)
    failure = candle(240,106,108,98,100)
    steps = list(zone_steps(GAP, [wick, failure, candle(300,100,110,99,108)], 180, 60))
    assert not steps[0][1]
    flip, = [z for z in steps[1][1] if z.kind == "IFVG"]
    assert (flip.source,flip.formed,flip.failed,flip.entry) == (0,180,300,106)
    assert (flip.lower,flip.upper,flip.side) == (106,111,-1)
    assert not any(z.kind == "IFVG" for z in steps[2][1])
    assert list(zone_steps(GAP,[wick,failure],180,60)) == steps[:2]
    assert not list(zone_steps(GAP,[replace(failure,t=900)],180,60))[0][1]
    jump = candle(180,100,101,99,100)
    assert not any(z.kind == "IFVG" for z in list(zone_steps(GAP,[jump],180,60))[0][1])


def test_breaker_requires_failed_valid_block_and_new_directional_break():
    _, ob = formations(GAP, 60, {(60,1):"BOS"})
    failure = candle(180,112,114,95,96)
    assert ob.flipped(failure,60,None) is None
    assert ob.flipped(replace(failure,c=100),60,"MSS") is None
    breaker = ob.flipped(failure,60,"MSS")
    assert (breaker.kind,breaker.side,breaker.entry) == ("BREAKER",-1,100)
    assert (breaker.structure,breaker.failure_break,breaker.failed) == ("BOS","MSS",240)
    assert breaker.flipped(mirror(failure),60,"BOS") is None


def baseline():
    # Deliberately include a Phase 1 winner. Its execution must not leak.
    return dict(session="2025-01-01", start=120, direction="long", key_time=0,
                key=101, first={}, raid={}, stop=95, target=125, confirmed=180,
                entry=107, level_time=60, fill_ms=180005, r=1.5, points=18, status="target")


def test_zone_orders_use_later_ask_and_do_not_inherit_other_fills():
    steps = list(zone_steps(GAP[:2], GAP[2:], 120, 60))
    ticks = np.array([[180000,110,111],[180001,111,112],[180002,110,111],[180003,125,126]])
    cases = compare(baseline(), steps, ticks, 3600, 60, None)
    assert tuple(cases) == KINDS
    assert cases["FVG"]["entry"] == 111
    assert cases["FVG"]["fill_ms"] == 180002
    assert cases["FVG"]["exit_ms"] == 180003
    for name in ("OB","IFVG","BREAKER"):
        assert cases[name]["status"] == "no_zone"
        assert "fill_ms" not in cases[name] and "r" not in cases[name] and "points" not in cases[name]
    later = dict(baseline(), confirmed=240)
    assert compare(later,steps,ticks,3600,60,None)["FVG"]["status"] == "no_zone"
    assert compare(baseline(),steps,ticks[:1],3600,60,180100)["FVG"]["status"] == "data_gap"
    assert compare(baseline(),steps,ticks[:3],3600,60,180100)["FVG"]["status"] == "unresolved_fill"


def test_first_touch_cannot_be_reused_after_spread_prevents_fill():
    order = dict(direction="long",entry=105,stop=95,target=120,confirmed=100,armed=150,
                 zone={"kind":"OB"})
    ticks = np.array([[150001,105,106],[150002,108,109],[150003,104,105],[150004,120,121]])
    assert execute(order,ticks,300000,None)["status"] == "block_used"
    assert execute(order,ticks[[0,2,3]],300000,None)["status"] == "target"


def test_comparison_pairs_only_resolved_positions_and_checks_identity():
    a = baseline()
    b = dict(a, start=240)
    summary = comparison_summary([dict(a,r=0.5,armed=180),
                                  dict(start=240,direction="long",status="no_zone")], [a,b])
    assert (summary["matched_closed"],summary["matched_delta_r"]) == (1,-1)
    with pytest.raises(ValueError,match="Mismatched"):
        comparison_summary([a],[b])
