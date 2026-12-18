"""Regression tests for matched tick and closed-bar decisions."""
from datetime import date

import numpy as np
import pytest

from research_backend.app import crt_ny as ny, three_candle_backtest as engine
from research_backend.app.midnight_market import Bar


DAY = date(2026, 12, 9)
OPEN, END = ny.bounds(DAY, "NY AM")
T = OPEN*1000


def compare(rows, close=105, side=1, gap=None):
    case = dict(direction="long" if side==1 else "short", intermediate=OPEN,
                raid={"c":105}, break_level=110, stop=90, entry=100, target=120)
    ticks = np.array([[T+dt,bid,ask] for dt,bid,ask in rows])
    if side == -1:
        for key in ("break_level","entry","stop","target"):
            case[key] = 210-case[key]
        ticks[:,1:] = 210-ticks[:,[2,1]]
        close = 210-close
    bars = [Bar(OPEN,105,115,95,close,10)]
    return ny.compare_clocks(case,side,bars,ticks,gap,END,(END+3600)*1000)


@pytest.mark.parametrize("side", [1,-1])
def test_wick_only_excludes_trigger_timestamp_and_duplicate_tick(side):
    result = compare([(1,111,112),(1,98,99),(2,99,100),(3,120,121)], side=side)
    c = result["intrabar"]
    assert c["armed_ms"] == T+1 and c["fill_ms"] == T+2 and c["r"] == 2
    assert "fill_ms" not in result["close"]


def test_same_setup_waits_for_different_retests():
    result = compare([(20,111,112),(40,99,100),(299999,112,113),
                      (300000,99,100),(300002,99,100),(300010,120,121)], close=112)
    assert result["intrabar"]["fill_ms"] == T+40
    assert result["close"]["armed_ms"] == T+300000
    assert result["close"]["fill_ms"] == T+300002
    assert result["close"]["exit_ms"] == result["intrabar"]["exit_ms"]


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("offset", [0, 1])
def test_trigger_already_through_target_cannot_win_a_later_retest(side, offset):
    result = compare([(offset,125,126),(5,99,100),(6,120,121)], side=side)
    assert all(c["status"] == "level_passed" and "fill_ms" not in c for c in result.values())


@pytest.mark.parametrize("bid", [89, 120])
def test_invalidation_exactly_at_m5_close_blocks_later_fill(bid):
    result = compare([(1,111,112),(299999,112,113),(300000,bid,bid+1),
                      (300001,99,100),(300002,120,121)], close=112)
    assert result["close"]["status"] == "level_passed"
    assert "fill_ms" not in result["close"]


def test_no_reentry_after_invalidation_or_gap():
    results = compare([(1,89,90),(100,111,112),(200,99,100)],close=112)
    assert all(c["status"]=="level_passed" for c in results.values())
    assert compare([(1,111,112),(2,99,100)],gap=T+300002)["intrabar"]["status"]=="unresolved_fill"
    assert compare([(1,105,106),(END*1000-T,111,112)])["intrabar"]["status"]=="no_break"


def test_hourly_smt_uses_aligned_extremes_and_no_ties():
    def lows(*values):
        return [Bar(i*3600,150,170,x,155,1) for i,x in enumerate(values)]
    left = lows(80,105,110,90)
    event = ny.hourly_smt(left,lows(110,85,95,75),1)["event"]
    assert event["hours"]==3 and event["leader"]=="peer"
    assert ny.hourly_smt(left,lows(110,105,85,75),1) is None
    assert ny.hourly_smt(left,lows(100,105,110,100),1) is None


def test_hourly_setup_is_frozen_at_0700_and_daily_sweep_is_optional():
    d = OPEN-14*3600
    hours = [Bar(d+i*3600,125,145,90,125,12) for i in range(14)]
    hours[9] = Bar(hours[9].t,125,150,80,125,12)
    hours[11] = Bar(hours[11].t,125,135,95,125,12)
    hours[12] = Bar(hours[12].t,125,150,110,125,12)
    hours[13] = Bar(hours[13].t,125,140,100,135,12)
    other = hours.copy()
    other[13] = Bar(hours[13].t,125,140,85,135,12)
    bars = [Bar(OPEN+i*300,125,140,115,135,1) for i in range(-24,0)]
    bars[3] = Bar(bars[3].t,125,150,110,125,1)
    bars[14] = Bar(bars[14].t,125,140,100,135,1)
    req = engine.NewYorkStudy(symbol="EURUSD", start=DAY, end=DAY)
    q = np.array([[T+1,151,152],[T+2,149,150],[T+3,252,253]])
    def attempt(settings, peer):
        return ny.attempt(DAY,None,hours,peer,bars,q,None,settings)["intrabar"]
    result = attempt(req,other)
    assert result["r"]==2 and result["entry"]==150 and result["intermediate"]==OPEN
    assert result == attempt(req,other+[Bar(OPEN,125,180,10,135,1)])
    assert attempt(req.model_copy(update={"require_daily":True}),other)["status"]=="missing_previous_day"
    assert "armed" not in attempt(req.model_copy(update={"first_hour":7}),other)


def test_session_reference_needs_a_completed_ny_hour():
    with pytest.raises(ValueError,match="07:00"):
        engine.NewYorkStudy(symbol="GBPUSD",start=DAY,end=DAY,smt_reference="session",first_hour=6)


def test_only_a_fresh_gap_inside_the_trigger_can_replace_a_level():
    bars = [Bar(0,95,100,90,99,3), Bar(300,99,116,98,115,4), Bar(600,115,118,110,117,2)]
    assert ny.retest(bars,0,1,120,89)[0] == 110
    assert ny.retest(bars,0,1,108,89) == (108,None)
    bars.append(Bar(900,117,119,110,112,2))
    assert ny.retest(bars,0,1,120,89) == (120,None)


def test_comparison_rejects_changed_setups_missing_sessions_and_early_fills():
    from scripts.crt_pair_study import validate_ny_pair

    case = dict(session=str(DAY), entry=100, stop=90, target=120, armed_ms=T, fill_ms=T+1)
    base = dict(version=ny.VERSION, policy={}, coverage={"sessions":1})
    rows = {"NY-intrabar":dict(base, cases=[case]),
            "NY-close":dict(base, cases=[dict(case, armed_ms=T+300000, fill_ms=T+300001)])}
    validate_ny_pair(rows)
    rows["NY-close"]["cases"] = [dict(case, stop=89)]
    with pytest.raises(ValueError, match="Unmatched"):
        validate_ny_pair(rows)
    rows["NY-close"]["cases"] = [dict(case, fill_ms=T)]
    with pytest.raises(ValueError, match="must follow"):
        validate_ny_pair(rows)
    rows["NY-close"]["cases"] = []
    with pytest.raises(ValueError, match="Incomplete"):
        validate_ny_pair(rows)
