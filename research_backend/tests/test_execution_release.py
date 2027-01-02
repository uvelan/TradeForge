"""Release guards for the independent NPZ execution experiments."""

import hashlib
import json
import sys
from dataclasses import replace

import numpy as np
import pytest

from scripts import execution_learning as ml
from scripts import execution_research as cli
from scripts import fx_retest_learning as fx
from scripts.execution_validation import compare


def session(folder, number, day, symbol="STOCK", *, compressed=False):
    bars = np.tile([0, 30000, 30020, 29990, 30000, 1000], (360, 1)).astype(np.int64)
    bars[:, 0] = np.arange(360)
    bars[46, 1:5] += number
    path = folder / f"bars-{number}-{compressed}.npz"
    (np.savez_compressed if compressed else np.savez)(path, bars=bars)
    return dict(day=day, symbol=symbol, file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def index(folder, name, rows):
    path = folder / name
    path.write_text(json.dumps(dict(venue="NSE", unit="ist-minute-paise", training_allowed=True, sessions=rows)))
    return path


def test_reused_path_and_recompressed_tape_rejected(tmp_path):
    a = session(tmp_path, 1, "2025-01-01")
    b = dict(a, day="2025-01-02", file="./" + a["file"])
    c = session(tmp_path, 1, "2025-01-02", compressed=True)
    for item in (b, c):
        with pytest.raises(ValueError, match="Reused"):
            cli.sessions(index(tmp_path, "index.json", [a, item]), "NSE")


def test_invalid_inputs_fail_before_open(tmp_path):
    p = index(tmp_path, "bad.json", [])
    with pytest.raises(ValueError):
        cli.sessions(p, "NSE")
    for delay in (True, 250.0, 0, 999):
        with pytest.raises(ValueError, match="delay"):
            cli.sessions(p, "FX", delay=delay)
    for d in (None, 17, "20250101"):
        with pytest.raises(ValueError):
            cli.sessions(index(tmp_path, "index.json", [dict(day=d, symbol="X", file="unused")]), "NSE")


def test_npz_fit_rejects_relabelled_evaluation_and_reports_policy(tmp_path, monkeypatch, capsys):
    rows = [session(tmp_path, i, f"2025-{1 + i // 2:02}-{1 + i % 2:02}") for i in range(4)]
    fit = index(tmp_path, "fit.json", rows)
    folder = tmp_path / "out"
    monkeypatch.setattr(
        sys, "argv", ["cli", "fit", "NSE", str(fit), str(folder), "--validation", "2025-02-01", "--test", "2025-03-01"]
    )
    cli.main()
    manifest = json.loads(capsys.readouterr().out)
    assert len(manifest["training_sessions"]) == 4
    assert manifest["quote_policy"] == ml.CASH
    test = index(tmp_path, "test.json", [session(tmp_path, 2, "2025-03-04", "OTHER", compressed=True)])
    monkeypatch.setattr(sys, "argv", ["cli", "test", "NSE", str(test), str(folder)])
    with pytest.raises(ValueError, match="Reused"):
        cli.main()
    index(tmp_path, "test.json", [session(tmp_path, 5, "2025-03-04")])
    cli.main()
    assert json.loads(capsys.readouterr().out)["quote_policy"] == ml.CASH
    manifest["training_sessions"] = manifest["training_sessions"][1:]
    (folder / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        cli.main()


def test_fx_quote_policy_bound_to_rows_manifest_and_artifact(tmp_path):
    def rows(day):
        return [
            ml.Event(day, "EURUSD", i, (i % 10,), True, None if i % 3 == 0 else i, quote_policy=ml.FX_LEGACY)
            for i in range(180)
        ]

    fit = rows("2025-01-01") + rows("2025-02-01")
    test = rows("2025-03-01")
    strict = [replace(r, quote_policy=ml.FX_STRICT) for r in test]
    folder = tmp_path / "model"
    meta = ml.fit(folder, "FX", fit, ("signal",), "2025-02-01", "2025-03-01")
    assert meta["quote_policy"] == ml.FX_LEGACY
    assert compare(folder, "FX", test, ("signal",))[0]["quote_policy"] == ml.FX_LEGACY
    for rows_ in (strict, test[:1] + strict[1:]):
        with pytest.raises(ValueError, match="policy"):
            ml.predict(folder, "FX", rows_, ("signal",))
    meta["quote_policy"] = ml.FX_STRICT
    (folder / "manifest.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError):
        ml.predict(folder, "FX", strict, ("signal",))
    del meta["quote_policy"]
    (folder / "manifest.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="policy"):
        ml.predict(folder, "FX", test, ("signal",))


def test_real_fx_events_retain_exact_policy():
    day = "2025-01-01"
    t = int(np.datetime64(day, "ms").astype(np.int64)) + np.arange(1440, dtype=np.int64) * 60000
    b = np.full_like(t, 110000)
    b[201:] += 10
    for strict, policy in ((True, ml.FX_STRICT), (False, ml.FX_LEGACY)):
        rows = fx.events("EURUSD", day, t, b, b + 2, strict_cost=strict)
        assert rows and all(r.quote_policy == policy for r in rows)


def test_bad_schema_and_wrong_archive_members_rejected(tmp_path):
    for entry in (None, [], {}, dict(day="2026-03-04", symbol="TEST", file=1)):
        with pytest.raises(ValueError):
            cli.sessions(index(tmp_path, "bad.json", [entry]), "NSE")
    a = session(tmp_path, 1, "2025-01-01")
    path = tmp_path / a["file"]
    np.savez(path, invalid=np.arange(3))
    a["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="arrays"):
        cli.sessions(index(tmp_path, "bad.json", [a]), "NSE")


def test_bad_event_dates_fail_closed():
    for d in (None, 17, "20260101", "2026-02-30"):
        rows = [ml.Event(d, "AAA", 0, (0,), True, 3.0)]
        with pytest.raises(ValueError):
            ml.dataset(rows, ("one",))
        with pytest.raises(ValueError):
            ml.partition(rows, "2026-03-01", "2026-04-01")
