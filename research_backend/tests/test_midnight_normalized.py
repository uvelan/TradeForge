from datetime import date, timedelta
from hashlib import sha256
import json

import numpy as np
import pytest

from research_backend.app import midnight_history as history
from research_backend.app.midnight_market import Bar, stamp
from research_backend.app.midnight_normalized import NormalizedMinutes, check_volume, reconstruct, slot_reference
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_compare import compare
from scripts.midnight_strategy_fixture import write_fixture
from scripts.midnight_verify_m1 import checked_minutes


DAY = date(2026, 6, 8)
START = stamp(DAY, 17)
CFG = rules_for("normalized")["variants"]["normalized"]


def test_frozen_model_risk_and_timing():
    original = rules_for("context")
    v5 = rules_for("normalized")
    assert v5["rule_version"] != original["rule_version"]
    for key, value in original["variants"]["context"].items():
        if key != "name":
            assert CFG[key] == value
    for key, value in original.items():
        if key not in ("variants", "rule_version"):
            assert v5[key] == value


def test_m1_only_recovers_a_missing_prior_minute():
    raw = np.array([[START + i * 60, 100, 104, 90, 101, 12] for i in range(1440)])
    ticks = np.delete(raw, 100, axis=0)
    raw[100, 2] = 150
    status, extra = checked_minutes(ticks, raw)
    assert status == "verified" and len(extra) == 1
    seen = {int(t[0]): Bar(*t.tolist()) for t in ticks}
    prior = reconstruct(seen, START, START + 86400, dict(status=status, extra=extra))
    assert prior.h == 150 and prior.v == 1440 * 12 and len(seen) == 1439
    assert reconstruct(seen, START, START + 86400, dict(status="insufficient", extra=[])) is None
    raw[50, 2] += 1
    assert checked_minutes(ticks, raw) == ("conflict", [])
    assert checked_minutes(ticks[:500], raw) == ("insufficient", [])


@pytest.mark.parametrize("row", [
    [START - 60, 10, 11, 9, 10, 2], [START + 86400, 10, 11, 9, 10, 2],
    [START, 10, 11, 9, 10, 2], [START + 60, 10, 11, 9, 10, 0],
    [START + 60, 10, 8, 9, 10, 2],
])
def test_reject_overlap_bad_prices_and_nonprior_rows(row):
    with pytest.raises(ValueError):
        reconstruct({START: Bar(START, 10, 12, 9, 11, 2)}, START, START + 86400,
                    dict(status="verified", extra=[row]))


def test_slot_volume_uses_prior_weekdays_across_dst_with_no_current_bar():
    day = date(2026, 3, 9)
    visited = []

    class Archive:
        def load(self, d):
            assert d.weekday() < 5 and d < day
            visited.append(d)
            t = stamp(d, 2)
            return None, {s: Bar(s, 1, 2, 1, 1, 10) for s in range(t, t+180, 60)}

    assert slot_reference(Archive(), day, stamp(day, 2), CFG) == (20, 30)
    assert visited[0] == day - timedelta(days=3) and len(set(visited)) == 20


@pytest.mark.parametrize("raw,reference,expected", [
    (False, 10, "VOLUME_NOT_ABOVE_MEDIAN"), (True, None, "SLOT_HISTORY_UNAVAILABLE"),
    (True, 40, "VOLUME_NOT_ABOVE_SLOT_MEDIAN"), (True, 39, None)
])
def test_volume_requires_both_strict_checks(raw, reference, expected):
    volume = dict(value=40, median=30 if raw else 50, passed=raw)
    minutes = NormalizedMinutes({}, {}, lambda t, cfg: (20 if reference else 9, reference))
    assert check_volume(volume, minutes, START, CFG) == expected
    assert volume["passed"] == (expected is None)


def test_v5_both_symbols_and_evidence_tamper(client, tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY", tmp_path)
    file = write_fixture(tmp_path)
    doc = json.loads(file.read_bytes())
    doc["partitions"].append(dict(symbol="AUDUSD", day=str(DAY), error="no ticks"))
    file.write_text(json.dumps(doc))
    (tmp_path / "calendar.json").write_text(json.dumps(dict(schema=1, taxonomy="test",
                                                           events=[], sources=[], coverage=[])))
    path = tmp_path / "verified-m1.json"
    path.write_text(json.dumps(dict(schema=1, feed=doc["feed"], quote_manifest_sha256=sha256(file.read_bytes()).hexdigest(),
                                    sessions={f"{s}/{DAY}": dict(status="insufficient", extra=[])
                                              for s in ("GBPUSD", "AUDUSD")})))
    out = tmp_path / "comparison-v5"
    compare(tmp_path, out, DAY, DAY, v5=True)
    pins = json.loads((out / "receipt.json").read_bytes())["pins"]
    assert set(pins) == set(history.V5_VARIANTS)
    assert "m1_sha256" not in pins["context"]
    route = f"/api/midnight/GBPUSD/{DAY}/normalized"
    assert client.get(route).status_code == 422
    params = {"run": pins["normalized"]["id"]}
    assert client.get(route, params=params).json()["coverage"]["m1"]["status"] == "insufficient"
    path.write_bytes(path.read_bytes() + b" ")
    assert client.get(route, params=params).status_code == 409
