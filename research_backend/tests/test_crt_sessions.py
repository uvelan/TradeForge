from datetime import date, datetime, UTC

import numpy as np
import pytest

from research_backend.app.crt_sessions import bounds, freeze, session_trade, sweep, window_at
from research_backend.app.midnight_market import Bar

DAY = date(2026, 3, 9)


@pytest.mark.parametrize("day,hour", [(date(2026,3,6),15),(DAY,14),(date(2026,11,2),15)])
def test_session_endpoints(day, hour):
    a,b = bounds(day,"SB AM")
    assert datetime.fromtimestamp(a, UTC).hour == hour
    assert window_at(a-1, True) is None and window_at(a, True) == "SB AM"
    assert window_at(b-1, True) == "SB AM" and window_at(b, True) is None
    assert window_at(a) == "NY AM"
    a,b = bounds(day, "Asia")
    assert b-a == 14400 and window_at(a) == "Asia" and window_at(b) is None


def test_early_sweep_and_later_retest_are_distinct_from_full_window():
    start,end = bounds(DAY, "SB AM")
    minutes = {t: Bar(t,110,130,100,110,1) for t in range(start-4500,end,60)}
    minutes[start-60] = Bar(start-60,109,110,95,102,1)
    minutes[start] = Bar(start,102,122,101,121,1)
    minutes[start+60] = Bar(start+60,121,125,116,120,1)
    q = np.array([[(start+120)*1000,115,116],[(start+120)*1000+1,115,116],[(start+121)*1000,130,131]])
    def play(model):
        return session_trade(minutes,q,DAY,"SB AM","CISD",model)
    assert play("Strict")["status"] == "no_sweep"
    case = play("Early sweep")
    assert case["status"] == "target" and case["target"] == 130
    assert case["sweep"] < start < case["confirmed"] < case["armed"]
    assert case["fill_ms"] == (start+120)*1000+1
    del minutes[start+180]
    assert play("Early sweep") == case
    del minutes[start]
    assert play("Early sweep")["status"] == "data_gap"


def test_asia_range_needs_every_minute_and_two_sided_raids_are_excluded():
    a,b = bounds(DAY,"Asia")
    minutes = {t:Bar(t,110,130,100,110,1) for t in range(a,b,60)}
    ref = freeze(minutes,a,b)
    assert ref.v == 240
    assert sweep(Bar(b,110,140,90,110,1),ref) == 0
    assert sweep(Bar(b,110,140,110,120,1),ref) == -1
    del minutes[a+60]
    assert freeze(minutes,a,b) is None
