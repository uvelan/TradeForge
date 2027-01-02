"""Cash holdout coverage must follow the model, calendar and peer availability."""

from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest

from scripts import entry_forecast, india_entry_pipeline
from scripts.entry_coverage import verify_cash_coverage


def fixture(monkeypatch, venue):
    names = {s: f"ID-{s}" for s in "ABCDEFGH"}
    control = {s: names[s] for s in "ABCDEF"}
    day = "2025-07-01"
    warmup = [f"2025-06-{i:02}" for i in range(1, 21)] if venue == "NSE" else []
    dates = [*warmup, day]
    b = np.tile([0, 30000, 30010, 29990, 30000, 1000], (360, 1)).astype(np.int64)
    b[:, 0] = np.arange(360)
    tape = {(d, s): b.copy() for s in names for d in dates}
    del tape[day, "H"]
    tape[day, "G"][:, 5] = 0

    def load(config, coverage):
        coverage["quarantine"] = [dict(symbol="H", at=day + "T09:15:00+05:30")] * 2
        return tape

    monkeypatch.setattr(india_entry_pipeline, "load", load)
    meta = dict(venue=venue, test=day, control_digest=entry_forecast.control_digest(control))
    cfg = dict(venue=venue, symbols=names, control=list(control), dates=dates)
    result = india_entry_pipeline.evaluate(cfg, SimpleNamespace(meta=meta))
    result["venue"] = venue
    verify_cash_coverage(result, meta)
    return result, meta


@pytest.mark.parametrize("venue", ["NSE", "BSE"])
def test_control_and_coverage_must_reconcile(monkeypatch, venue):
    result, meta = fixture(monkeypatch, venue)
    for key, value in (
        ("expected", -1),
        ("missing", 0),
        ("priced", 7),
        ("test_quarantined", 2),
        ("warmup_missing", 1),
        ("warmup_quarantined", 1),
        ("warmup_expected", 7),
        ("supported", dict(narrow=0, wide=0)),
        ("supported", dict(narrow=1, wide=1, model=999)),
        ("control", ["A"]),
        ("symbols", ["A"]),
    ):
        altered = deepcopy(result)
        altered["coverage"][key] = value
        with pytest.raises(ValueError):
            verify_cash_coverage(altered, meta)
    for key in ("instrument_ids", "peer_slots", "sessions"):
        altered = deepcopy(result)
        mapping = altered["coverage"][key]
        if key == "instrument_ids":
            mapping["A"] = "SWAPPED"
        elif key == "sessions":
            del mapping[meta["test"]]["A"]
        else:
            mapping[meta["test"]]["narrow"] -= 1
        with pytest.raises(ValueError):
            verify_cash_coverage(altered, meta)
    with pytest.raises(ValueError):
        verify_cash_coverage(result, dict(meta, test="2025-08-01"))


def test_choices_require_priced_and_eligible_peer_minutes(monkeypatch):
    result, meta = fixture(monkeypatch, "BSE")
    for key in ("decisions", "narrow_choices"):
        for name in ("G", "H"):
            altered = deepcopy(result)
            altered[key] = [dict(day=meta["test"], symbol=name, minute=30)]
            with pytest.raises(ValueError):
                verify_cash_coverage(altered, meta)


def test_nse_requires_history_for_each_eligible_symbol(monkeypatch):
    result, meta = fixture(monkeypatch, "NSE")
    c = result["coverage"]
    # Other symbols still cover every slot. Only A lost its twentieth volume session.
    c["sessions"]["2025-06-01"]["A"] = None
    with pytest.raises(ValueError, match="history"):
        verify_cash_coverage(result, meta)
