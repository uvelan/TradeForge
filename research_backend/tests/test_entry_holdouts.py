"""Historical execution boundary and quote continuity regressions."""

import numpy as np
import pytest

from scripts import execution_learning as ml
from scripts import fx_retest_learning as fx


def test_dates_cannot_be_lexically_misordered():
    rows = [ml.Event(d, "EURUSD", 1, (1.0,), True, 1.0) for d in ("2026-01-01", "2026-03-10")]
    with pytest.raises(ValueError):
        ml.partition(rows, "2026-02-01", "20260301")
    with pytest.raises(ValueError):
        ml.partition(rows, "2026-02-01", "2026-03-01")


def test_session_gap_invalidates_quote_coverage():
    start = int(np.datetime64("2026-01-01", "ms").astype(np.int64))
    ms = start + np.r_[np.arange(148, 181), np.arange(202, 1245)] * 60000
    b = np.full(len(ms), 10000, dtype=np.int64)
    with pytest.raises(ValueError, match="Incomplete"):
        fx.events("EURUSD", "2026-01-01", ms, b, b + 1)


def test_wider_fill_quote_vetoes_without_relaxing_original_risk():
    t = np.array([0, 110, 360, 1000, 660000])
    b = np.array([100025, 100019, 100013, 100400, 100400])
    a = b + np.array([2, 2, 8, 2, 2])
    args = (t, b, a, 0, 1, 100010, 100020, 100025, 250, 660000)
    assert fx.retest(*args)[1] is not None
    assert fx.retest(*args, strict_cost=True) == (360, None)


def fixture():
    b = np.full((360, 6), 30000, dtype=np.int64)
    b[:, 0] = np.arange(360)
    b[:, 2] = 30020
    b[:, 3] = 29980
    b[:, 5] = 1000
    b[26:31, 5] = 2000
    return b


def test_failed_breakdown_requires_reclaim_and_ignores_future():
    from scripts import india_entry_study as ind

    b = fixture()
    b[:15, 3] = 29800
    b[26:31, 1:5] = [
        [29990, 30000, 29710, 29760],
        [29760, 29790, 29720, 29780],
        [29780, 29830, 29770, 29820],
        [29820, 29860, 29800, 29850],
        [29850, 29890, 29830, 29880],
    ]
    hist = np.full((20, 360), 1000)
    before = ind.candidates("NSE", b, hist)
    assert before[30].kind == "reclaim"
    b[31:, 1:5] += 1000
    assert ind.candidates("NSE", b, hist)[30] == before[30]
    b[30, 4] = 29840
    assert 30 not in ind.candidates("NSE", b, hist)
    assert not ind.candidates("NSE", b, hist[:19])


def test_first_eligible_slot_excludes_later_scores():
    from scripts.india_entry_study import Entry, first

    choices = {(35, "D"): Entry("reclaim", 20.0), (30, "B"): Entry("pullback", 1.0), (30, "A"): Entry("reclaim", 2.0)}
    assert first(choices) == (30, "A")
    assert first(choices, "pullback") == (30, "B")
    assert first({}) is None


def test_archive_boundaries(tmp_path):
    import hashlib
    import zipfile

    from scripts.fx_archive_study import month_rows, sessions

    for delays in [(), (250, 250), (250.0,), (51,)]:
        with pytest.raises(ValueError, match="delays"):
            month_rows(tmp_path, "2025-01", {}, delays)
    p = tmp_path / "ticks.zip"

    def packet(suffix):
        data = "Symbol,Timestamp,Bid,Ask\n" + "".join(
            f"EURUSD_Raw_Spread,2025-01-02 {i // 60:02}:{i % 60:02}:00.{suffix}Z,1.10000,1.10002\n" for i in range(1440)
        )
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("Exness_EURUSD_Raw_Spread_2025_01.csv", data)
        return hashlib.sha256(p.read_bytes()).hexdigest()

    bad = packet("000001")
    with pytest.raises(ValueError, match="millisecond"):
        list(sessions(p, "EURUSD", "2025-01", bad))
    good = packet("000")
    with pytest.raises(ValueError, match="Changed"):
        list(sessions(p, "EURUSD", "2025-01", bad))
    rows = dict(sessions(p, "EURUSD", "2025-01", good))
    assert rows["2025-01-01"] is None
    assert fx.events("EURUSD", "2025-01-02", *rows["2025-01-02"]) == []


def test_india_calendar_and_quality_guards():
    from scripts.india_entry_study import candidates, study

    day = "2026-07-01"
    tape = {(day, "A"): fixture()}
    for days in [["2026-12-31", "20260701"], [day, day], ["2026-07-02"]]:
        with pytest.raises(ValueError):
            study("NSE", days, tape, days[0], symbols=["A"])
    for bad in [(2, 2), (2.0,), (-1,)]:
        with pytest.raises(ValueError):
            study("NSE", [day], tape, day, symbols=["A"], slips=bad)
    for x in (np.nan, np.inf, 2.5):
        with pytest.raises(ValueError):
            candidates("NSE", fixture(), np.full((20, 360), x))


def test_pullback_and_daily_slot_with_missing_name():
    from scripts.india_entry_study import candidates, study

    b = fixture()
    b[12, 2] = 30330
    b[25, 2] = b[25, 4] = 30060
    b[29, 2] = 30060
    b[29, 4] = 30045
    b[30, 2] = 30090
    b[30, 4] = 30075
    days = [f"2026-07-{i:02}" for i in range(1, 22)]
    earlier = np.full((20, 360), 1000, dtype=np.int64)
    assert candidates("BSE", b, earlier)[30].kind == "pullback"
    tape = {(day, "A"): fixture() for day in days}
    for x in tape.values():
        x[:, 5] = 1000
    tape[days[-1], "A"] = b
    report = study("BSE", days, tape, days[-1], symbols=["A", "B"])
    assert report["missing"] == 21 and report["missing_test"] == 1
    assert report["signals"]["combined"] == 1
    for slip in ("2", "5"):
        (trade,) = report["books"][slip]["combined"]["trades"]
        assert trade["minute"] == 30 and trade["commitment"] <= 100000
    b[46:, 5] = 0
    assert study("BSE", days, tape, days[-1], symbols=["A"])["books"]["2"]["combined"]["unresolved"]


def test_invalid_manifest_dates_rejected_before_prediction(tmp_path):
    import json

    (tmp_path / "manifest.json").write_text(json.dumps(dict(validation="2025-06-01", test="20250701")))
    with pytest.raises(ValueError, match="canonical"):
        ml.predict(tmp_path, "FX", [], ())


def test_no_priced_test_coverage():
    from scripts.india_entry_study import study

    days = ["2026-06-30", "2026-07-01"]
    empty = fixture()
    empty[:, 5] = 0
    for missing in (None, empty):
        tape = {(days[0], "A"): fixture(), (days[1], "A"): missing}
        with pytest.raises(ValueError, match="priced"):
            study("NSE", days, tape, days[1], symbols=["A"])
