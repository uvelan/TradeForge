"""Offline audit of first-tick decisions, cancelled reservations and fill locks."""

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from scripts import entry_forecast as forecast
from scripts import fx_entry_pipeline as pipeline
from scripts.execution_learning import FX_STRICT, Event

DAY = "2022-01-03"
MIDNIGHT = int(datetime.fromisoformat(DAY).replace(tzinfo=UTC).timestamp()) * 1000


def setup(minute, **changes):
    fields = dict(
        minute=minute,
        direction=1,
        atr=30,
        move5=5,
        move15=1,
        move30=40,
        impulse=2,
        gap=10,
        path_efficiency=0.3,
        spread=1,
    )
    fields.update(changes)
    return dict(
        day=DAY,
        symbol="EURUSD",
        minute=minute,
        at=MIDNIGHT + minute * 60000,
        features=tuple(fields.get(k, 0) for k in forecast.features("FX")),
    )


def test_pipeline_records_unfilled_and_blocked_decisions(monkeypatch):
    item = setup(180)
    at = item["at"]
    row = Event(**item, quality=True, net=None, end=at + 400, quote_policy=FX_STRICT)
    rows = [replace(row, features=row.features[:-2])]
    monkeypatch.setattr(pipeline, "stream", lambda *_: [(row.symbol, DAY, None, rows, [row], {})])
    monkeypatch.setattr(pipeline, "observe", lambda *args: ([replace(rows[0], end=None)], {}))
    model = SimpleNamespace(meta=dict(cutoff=0, tail_cap=0.5), predict=lambda *_: [forecast.Forecast(1, 10, 0.5, 0.1)])
    result = pipeline.evaluate({}, model)
    (decision,) = result["decisions"]
    assert decision["at"] == at
    assert decision["scenarios"] == {
        "250": dict(end=at + 400, net=None),
        "500": dict(end=None, net=None),
        "1000": dict(end=None, net=None),
    }
    from scripts.entry_fx_audit import verify_replay

    for delay in (250, 500, 1000):
        for arm, book in result["books"][delay].items():
            verify_replay(result, delay, arm, book, result["trades"][delay][arm])
    assert result["books"][250]["reference"]["attempts"] == 1
    assert result["books"][500]["reference"]["attempts"] == 0
    assert result["books"][250]["model"]["attempts"] == 0


def test_setup_needs_real_gap_direction_and_first_tick():
    from scripts.entry_fx_audit import verify_setup

    row = setup(180)
    verify_setup(row)
    verify_setup(dict(row, at=row["at"] + 10000))
    for changes in [dict(gap=1, spread=2), dict(gap=0), dict(direction=0), dict(distance=-11), dict(spread=6)]:
        with pytest.raises(ValueError, match="setup"):
            verify_setup(setup(180, **changes))
    for delta in (-1, 10001):
        with pytest.raises(ValueError, match="setup"):
            verify_setup(dict(row, at=row["at"] + delta))


def candidate(minute, net, *, reason="selected", offset=0):
    row = setup(minute)
    row["at"] += offset
    end = row["at"] + 20000
    row["reason"] = reason
    row["scenarios"] = {str(delay): dict(end=end, net=net) for delay in (250, 500, 1000)}
    return row


def trade(row, delay=250):
    outcome = row["scenarios"][str(delay)]
    return dict(
        day=DAY,
        symbol=row["symbol"],
        minute=row["minute"],
        opened=row["at"] + 100 + delay,
        exit=outcome["end"],
        net=outcome["net"],
    )


def test_cooldown_starts_at_exit_and_blocks_decision_before_late_fill():
    from scripts.entry_fx_audit import verify_replay

    a = candidate(180, -110)
    b = candidate(181, -110)
    late = dict(trade(b), opened=a["at"] + 90000, exit=a["at"] + 92000)
    b["scenarios"]["250"]["end"] = late["exit"]
    result = dict(decisions=[a, b])
    verify_replay(result, 250, "reference", dict(attempts=1), [trade(a)])
    with pytest.raises(ValueError, match="attempts"):
        verify_replay(result, 250, "reference", dict(attempts=2), [trade(a), late])


def test_cancellations_consume_attempts_and_change_arm_specific_fill_keys():
    from scripts.entry_fx_audit import verify_replay

    a, b, c = (candidate(m, None, reason="structure") for m in (180, 182, 184))
    d = candidate(186, -10, reason="nonpositive")
    e = candidate(188, 12, offset=400)
    f = candidate(190, 300)
    result = dict(decisions=[a, b, c, d, e, f])
    verify_replay(result, 250, "reference", dict(attempts=3), [])
    verify_replay(result, 250, "filtered", dict(attempts=2), [trade(d), trade(e)])
    verify_replay(result, 250, "model", dict(attempts=1), [trade(e)])
    with pytest.raises(ValueError, match="attempts"):
        verify_replay(result, 250, "reference", dict(attempts=4), [])
    for changed in [trade(f), dict(trade(e), net=19), dict(trade(e), opened=e["at"] + 349)]:
        with pytest.raises(ValueError):
            verify_replay(result, 250, "model", dict(attempts=1), [changed])


def test_replay_requires_each_delay_and_valid_end_even_when_blocked():
    from scripts.entry_fx_audit import verify_replay

    row = candidate(180, None, reason="structure")
    result = dict(decisions=[row])
    for end, net in [(None, 0), (row["at"] + 349, None), (row["at"] + 70000, None), (row["at"] + 350, 2)]:
        row["scenarios"]["250"] = dict(end=end, net=net)
        with pytest.raises(ValueError, match="outcome"):
            verify_replay(result, 250, "model", dict(attempts=0), [])
    del row["scenarios"]["250"]
    with pytest.raises(ValueError, match="scenarios"):
        verify_replay(result, 500, "model", dict(attempts=0), [])
