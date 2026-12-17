from datetime import date

import numpy as np
import pytest

from scripts.midnight_context_audit import diagnose, previous_window


@pytest.mark.parametrize("day,opening,close", [
    (date(2025, 3, 10), date(2025, 3, 6), date(2025, 3, 7)),
    (date(2025, 3, 11), date(2025, 3, 9), date(2025, 3, 10)),
    (date(2025, 11, 3), date(2025, 10, 30), date(2025, 10, 31)),
    (date(2025, 11, 4), date(2025, 11, 2), date(2025, 11, 3)),
])
def test_independent_fx_day_bounds(day, opening, close):
    from research_backend.app.midnight_market import stamp
    start, end, minute = previous_window(day)
    assert (start, end) == (opening, close)
    assert minute * 60 == stamp(opening, 17) == stamp(close, 17) - 86400


def test_gap_diagnostic_never_invents_minutes():
    assert diagnose(np.arange(5, 1440))["complete"]
    ticks = np.setdiff1d(np.arange(-60, 1500), [0, 1, 5, 6, 60, 180, 1439])
    report = diagnose(ticks)
    assert not report["complete"] and report["omitted_opening"] == 2
    assert report["longest"] == 2 and report["missing"] == 5
    assert report["intervals"] == "17:05/2 18:00/1 20:00/1 16:59/1"
    assert report["missing_1655_1659"] == 1
    assert diagnose(np.array([], dtype=np.int64))["missing"] == 1435
