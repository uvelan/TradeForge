"""Offline regression checks for the independent entry research workflow."""

import json
from collections import deque
from dataclasses import replace
from hashlib import sha256
from types import SimpleNamespace

import numpy as np
import pytest

from scripts import entry_forecast as ml
from scripts import entry_pipeline as cli
from scripts import fx_entry_pipeline as fx
from scripts import india_entry_pipeline as india
from scripts.execution_learning import Event


def test_two_head_roundtrip_and_holdout_boundaries(tmp_path):
    folder = tmp_path / "NSE"
    rows = []
    gross = []
    for d in ("2024-08-01", "2025-01-01"):
        for i in range(160):
            x = (float(i),) * len(ml.features("NSE"))
            rows.append(Event(d, f"S{i}", 30, x, True, i - 50 - i % 3))
            gross.append(i - 40)
    digest = ml.fit(folder, "NSE", rows, gross, "2025-01-01", "2025-07-01")
    p = ml.Predictor(folder, "NSE", digest)
    sample = replace(rows[0], day="2025-07-01", net=None)
    (f,) = p.predict("NSE", [sample])
    assert f.cost > 0 and f.value == f.gross - f.cost
    assert p.predict("NSE", [replace(sample, net=-999)]) == [f]
    with pytest.raises(ValueError, match="pre-test"):
        p.predict("NSE", rows[:1])
    with pytest.raises(ValueError, match="Incompatible"):
        ml.Predictor(folder, "BSE", digest)
    with pytest.raises(ValueError, match="leakage"):
        ml.fit(tmp_path / "bad", "NSE", rows + [sample], gross + [None], "2025-01-01", "2025-07-01")
    with pytest.raises(ValueError, match="manifest"):
        ml.Predictor(folder, "NSE", "0" * 64)
    (folder / "cost.ubj").write_bytes((folder / "gross.ubj").read_bytes())
    with pytest.raises(ValueError):
        ml.Predictor(folder, "NSE", digest)


def test_gate_never_turns_nonfinite_or_rejected_values_into_orders():
    meta = dict(cutoff=1, tail_cap=0.2)
    f = ml.Forecast(8, 4, 0.5, 0.1)
    assert ml.decision(meta, True, f) == "selected"
    assert ml.decision(meta, False, f) == "structure"
    assert ml.decision(meta, True, replace(f, cost=9)) == "nonpositive"
    assert ml.decision(meta, True, replace(f, fill=0.1)) == "percentile"
    assert ml.decision(meta, True, replace(f, overrun=0.3)) == "tail"
    for field in vars(f):
        for v in (np.nan, np.inf):
            with pytest.raises(ValueError):
                ml.decision(meta, True, replace(f, **{field: v}))


def test_fx_context_excludes_later_quotes_at_same_timestamp():
    t = np.array([0, 299000, 300000, 300000, 301000])
    b = np.array([500, 502, 504, 300, 800])
    assert fx.context(t, b, b + 2, 300000) == (2, 2)
    values = dict(move30=10, path_efficiency=0.2)

    def state():
        return fx.regime(tuple(values.get(k, 0) for k in ml.features("FX")))

    assert state() == "trend"
    values.update(path_efficiency=0.01)
    assert state() == "range"
    values.update(move30=-1)
    assert state() == "countertrend"
    values.update(prior_jump=25)
    assert state() == "shock"


def test_quiet_fx_and_duplicate_coverage(monkeypatch):
    day = "2022-01-03"
    t = int(np.datetime64(day, "ms").astype(np.int64)) + np.arange(1440) * 60000
    b = np.full_like(t, 100000)
    cfg = dict(months=["2022-01"], root=".", receipts={f"Exness_{s}_Raw_Spread_2022_01.zip": "h" for s in fx.fx.PAIRS})
    monkeypatch.setattr(fx, "sessions", lambda *args: [(day, (t, b, b + 2))])
    r = fx.evaluate(cfg, SimpleNamespace(predict=lambda venue, rows: []))
    assert r["events"] == r["priced"] == r["books"][250]["model"]["fills"] == 0
    assert r["diagnostic_only"] and not r["order_authority"]
    monkeypatch.setattr(fx, "sessions", lambda *args: [(day, None)] * 2)
    with pytest.raises(ValueError, match="Duplicate pair"):
        list(fx.stream(cfg, {}))
    with pytest.raises(ValueError, match="Duplicate"):
        list(fx.stream(dict(cfg, months=cfg["months"] * 2), {}))


def block():
    b = np.tile([0, 30000, 30010, 29990, 30000, 1000], (360, 1)).astype(np.int64)
    b[:, 0] = np.arange(360)
    return b


def test_training_labels_respect_fill_cap_and_actual_timer():
    b = block()
    b[46, 1:5] = 30100
    gross, net = india.label("NSE", b, 30)
    assert gross == 100 and net < gross
    b[31, 1:5] = 100000
    assert india.label("NSE", b, 30) == (None, None)
    b[31, 5] = 0
    assert india.label("NSE", b, 30) == (None, None)


def test_nse_history_and_persistence_exclude_future():
    b = block()
    b[0, 4] = 29990
    b[15, 4] = 30005
    b[30, 4] = 30010
    prefix = india.extend((), 30, *india.inputs(b))
    b[31:, 1:5] = 10000
    assert prefix == india.extend((), 30, *india.inputs(b))
    assert india.structure("NSE", dict(prior_trend=3, vwap_slope_prior=1, move30=5))
    assert not india.structure("NSE", dict(prior_trend=3, vwap_slope_prior=-1, move30=5))
    hist = {"A": deque([b[:, 5]] * 19)}
    assert india.choose("NSE", "2025-07-01", {"A": b}, hist, {"A"})[-1]["wide"] == 0
    hist["A"].append(b[:, 5])
    assert india.choose("NSE", "2025-07-01", {"A": b}, hist, {"A"})[-1]["wide"] > 0


def test_bse_missing_narrow_control_and_unresolved_book(monkeypatch):
    day = "2025-07-01"
    tape = {(day, s): block() for s in "ABCDEF"}
    b = tape[day, "A"]
    b[29, 1:5] = [30000, 30000, 29600, 29600]
    b[30, 1:] = [29600, 29700, 29500, 29700, 2000]
    b[46:, 5] = 0

    def load(config, coverage):
        coverage["quarantine"] = [dict(symbol="G", at=day + "T09:15:00+05:30")] * 2
        return tape

    monkeypatch.setattr(india, "load", load)
    config = dict(venue="BSE", control="ABCDEG", symbols=list("ABCDEFG"), dates=[day])
    model = SimpleNamespace(
        meta=dict(test=day, cutoff=1, tail_cap=0), predict=lambda v, r: [ml.Forecast(100, 10, 1, 0)]
    )
    with pytest.raises(ValueError, match="coverage"):
        india.evaluate(config, model)
    r = india.evaluate(dict(config, control="ABCDEF"), model)
    assert r["coverage"]["missing"] == 1
    assert r["coverage"]["test_quarantined"] == 1
    for slip in [2, 5]:
        ref = r["books"][slip]["reference"]
        assert ref["unresolved"] and not ref["complete"] and "delta_per_fill_ci" not in ref


def test_cli_rejects_changed_inputs_and_nonconsecutive_months(tmp_path):
    path = tmp_path / "run.json"
    path.write_text(json.dumps(dict(months=["2025-01", "2025-03"])))
    with pytest.raises(ValueError, match="mismatch"):
        cli.read_config(path, "0" * 64)
    with pytest.raises(ValueError, match="Missing month"):
        cli.read_config(path, sha256(path.read_bytes()).hexdigest())


def test_bse_forecast_to_exit_with_real_model_and_compressed_pages(tmp_path):
    import gzip
    from datetime import datetime, timedelta

    folder = tmp_path / "BSE"
    rows = []
    gross = []
    for day in ("2024-09-02", "2025-01-01"):
        for i in range(150):
            rows.append(Event(day, "ABCDEF"[i % 6], 30 + i // 6, (1.0,) * len(ml.features("BSE")), True, 100 + i % 2))
            gross.append(110 + i % 3)
    names = {s: f"TEST{s}" for s in "ABCDEF"}
    with pytest.raises(ValueError, match="control"):
        ml.fit(folder, "BSE", rows, gross, "2025-01-01", "2025-07-01", symbols={"A": "TESTA"})
    digest = ml.fit(folder, "BSE", rows, gross, "2025-01-01", "2025-07-01", symbols=names)
    day = "2025-07-01"
    pages = {}
    for s, k in names.items():
        b = block()
        if s == "A":
            b[29, 1:5] = [30000, 30000, 29600, 29600]
            b[30, 1:] = [29600, 29750, 29500, 29750, 2000]
            b[46, 1:5] = 30100
        start = datetime.fromisoformat(day + "T09:15:00+05:30")
        rows = [
            [(start + timedelta(minutes=int(m))).isoformat(), o / 100, h / 100, low / 100, c / 100, int(v)]
            for m, o, h, low, c, v in b
        ]
        path = tmp_path / f"BSE-{k}-7.json.gz"
        path.write_bytes(gzip.compress(json.dumps(dict(status="success", data=dict(candles=rows))).encode()))
        pages[k] = dict(path=str(path), sha256=sha256(path.read_bytes()).hexdigest())
    cfg = tmp_path / "test.json"
    cfg.write_text(
        json.dumps(
            dict(
                venue="BSE",
                control=list(names),
                symbols=names,
                dates=[day],
                pages={"2025-07": pages},
                months=["2025-07"],
                validation="2025-01-01",
                test=day,
            )
        )
    )
    h = sha256(cfg.read_bytes()).hexdigest()
    dest = tmp_path / "result.json"
    cli.run("evaluate", cfg, h, folder, dest, digest)
    result = json.loads(dest.read_bytes())
    assert result["order_authority"] is False and result["reasons"] == {"selected": 1}
    for s in ("2", "5"):
        (trade,) = result["trades"][s]["model"]
        assert trade["gross"] == 100 and trade["commitment"] <= 100000
        assert trade["minute"] == 30 and trade["exit"] == 46
    with pytest.raises(FileExistsError):
        cli.run("evaluate", cfg, h, folder, dest, digest)
    changed = tmp_path / "subset.json"
    altered = json.loads(cfg.read_bytes())
    altered["control"].pop()
    changed.write_text(json.dumps(altered))
    with pytest.raises(ValueError, match="control"):
        cli.run(
            "evaluate",
            changed,
            sha256(changed.read_bytes()).hexdigest(),
            folder,
            tmp_path / "subset-result.json",
            digest,
        )
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Changed candle"):
        cli.run("evaluate", cfg, h, folder, tmp_path / "changed.json", digest)

    from scripts.entry_audit import audit

    report = audit(result, folder)
    assert report["reference_fills"] == 1 and report["positive"] == 1
    assert report["conditional_on_reference_fills"]["gross"]["observed"] == 100
    for field, value in (("wins", 123), ("drawdown", -1), ("gross_per_fill", 0)):
        altered = json.loads(dest.read_bytes())
        altered["books"]["2"]["model"][field] = value
        with pytest.raises(ValueError):
            audit(altered, folder)
    altered = json.loads(dest.read_bytes())
    for section in ("books", "trades"):
        altered[section]["5"]["model"] = altered[section]["2"]["model"]
    with pytest.raises(ValueError):
        audit(altered, folder)
    for arm, field, value in [("narrow", "symbol", "OUTSIDE"), ("model", "exit", 47)]:
        altered = json.loads(dest.read_bytes())
        altered["trades"]["2"][arm][0][field] = value
        with pytest.raises(ValueError):
            audit(altered, folder)
    altered = json.loads(dest.read_bytes())
    altered["decisions"][0]["minute"] += 1
    with pytest.raises(ValueError):
        audit(altered, folder)
    for change in ("delay", "extra", "timer", "digest"):
        altered = json.loads(dest.read_bytes())
        if change == "delay":
            altered["books"]["0"] = {"model": {"net": 99999999}}
        elif change == "extra":
            altered["books"]["2"]["model"]["misleading"] = 1
        elif change == "timer":
            for trades in altered["trades"]["5"].values():
                for t in trades:
                    t["exit"] += 1
        else:
            altered["inputs"] = "broken"
        with pytest.raises(ValueError):
            audit(altered, folder)
    result["trades"]["2"]["model"][0]["fees"] += 1
    with pytest.raises(ValueError, match="costs"):
        audit(result, folder)

    result = json.loads(dest.read_bytes())
    result["decisions"][0]["expected"] += 1
    with pytest.raises(ValueError, match="forecast"):
        audit(result, folder)
    result = json.loads(dest.read_bytes())
    result["books"]["2"]["model"]["peak"] += 1
    with pytest.raises(ValueError, match="peak"):
        audit(result, folder)
    result = json.loads(dest.read_bytes())
    result["books"]["5"]["reference"]["slip"] += 1
    with pytest.raises(ValueError, match="component"):
        audit(result, folder)


def test_workflow_rejects_changed_cohort_before_training(tmp_path):
    from scripts.entry_workflow import execute

    inputs = dict(
        venue="BSE", months=["2024-12", "2025-01"], symbols={"A": "ID1"}, validation="2025-01-01", test="2025-02-01"
    )
    fit = tmp_path / "fit.json"
    fit.write_text(json.dumps(inputs))
    test = tmp_path / "test.json"
    test.write_text(json.dumps(dict(inputs, months=["2025-02"], control=["A"], symbols={"A": "ID2"})))
    with pytest.raises(ValueError, match="identity"):
        execute(
            fit, sha256(fit.read_bytes()).hexdigest(), test, sha256(test.read_bytes()).hexdigest(), tmp_path / "new"
        )
    assert not (tmp_path / "new").exists()


def test_open_cash_admission_and_order():
    from scripts.entry_audit import admission, cash_checks, key

    u = dict(day="2025-07-01", symbol="A", minute=30, buy=100, commitment=102)
    f = dict(reason="structure", expected=5)
    for arm in ("model", "filtered"):
        with pytest.raises(ValueError, match="admission"):
            admission(arm, u, {key(u): f})
    with pytest.raises(ValueError, match="admission"):
        admission("reference", u, {})
    assert admission("reference", u, {key(u): f}) == f
    b = dict(unresolved=u, blocked={}, closed=1)
    with pytest.raises(ValueError, match="order"):
        cash_checks("BSE", b, [dict(u, day="2025-07-02")], 2)


def test_fx_audit_validates_risk_clock_and_scenario():
    from scripts.entry_audit import verify_fx_book

    day = "2022-01-03"
    coverage = {"EURUSD/" + day: "events"}
    start = int(np.datetime64(day, "ms").astype(np.int64)) + 180 * 60000
    t = dict(
        day=day,
        symbol="EURUSD",
        minute=180,
        delay_ms=250,
        opened=start + 370,
        exit=start + 800,
        closed=start + 800,
        net=-110,
        fees=8,
        slip=2,
        exit_jump=-30,
        gap_ms=10,
    )
    b = dict(attempts=1, overrun=1, jump_exits=1)
    verify_fx_book(coverage, b, [t], 250, 1)
    for field, value in [
        ("closed", start + 370),
        ("exit", 0),
        ("fees", 7),
        ("slip", 3),
        ("opened", start),
        ("delay_ms", 500),
    ]:
        with pytest.raises(ValueError):
            verify_fx_book(coverage, b, [dict(t, **{field: value})], 250, 1)
    for k in b:
        with pytest.raises(ValueError):
            verify_fx_book(coverage, dict(b, **{k: 0}), [t], 250, 1)
    for first in (-100, 20):
        other = dict(t, opened=start + 900, exit=start + 950, closed=start + 950, exit_jump=0)
        with pytest.raises(ValueError):
            verify_fx_book(coverage, dict(b, attempts=2), [dict(t, net=first), other], 250, 2)


def test_unfilled_fx_decisions_need_covered_identity_and_eligible_spread(monkeypatch):
    from scripts import entry_forecast
    from scripts.entry_audit import verify_decisions

    day = "2022-01-03"
    f = ml.Forecast(1, 10, 0.5, 0.1)
    monkeypatch.setattr(
        entry_forecast,
        "Predictor",
        lambda *args: SimpleNamespace(meta=dict(cutoff=0, tail_cap=0.2), predict=lambda v, r: [f]),
    )
    fields = dict(
        minute=300, direction=1, atr=30, move5=5, move15=1, move30=40, impulse=2, gap=10, path_efficiency=0.3, spread=1
    )
    values = [fields.get(k, 0) for k in ml.features("FX")]
    row = dict(
        day=day,
        symbol="EURUSD",
        minute=300,
        at=int(np.datetime64(day, "ms").astype(np.int64)) + 300 * 60000,
        features=values,
        reason="nonpositive",
        state="trend",
        expected=f.value,
        **vars(f),
    )
    result = dict(venue="FX", manifest_digest="fixture", coverage={"EURUSD/" + day: "events"}, decisions=[row])
    verify_decisions(result, None)
    bad_spread = list(values)
    bad_spread[2] = 6
    for change in [dict(symbol="NSE"), dict(day="2050-01-01"), dict(minute=299), dict(features=bad_spread)]:
        with pytest.raises(ValueError):
            verify_decisions(dict(result, decisions=[dict(row, **change)]), None)


def test_strict_quote_and_pending_cash_checks(tmp_path):
    from scripts.entry_audit import verify_cash_scenario

    row = Event("2024-01-01", "EURUSD", 300, (1.0,) * len(ml.features("FX")), True, 10)
    with pytest.raises(ValueError, match="policy"):
        ml.fit(tmp_path / "stale", "FX", [row], [25], "2025-01-01", "2025-07-01")
    pending = dict(raw_buy=-1, buy=100)
    with pytest.raises(ValueError, match="pending"):
        verify_cash_scenario(dict(unresolved=pending, after_slip=0, gross=0, slip=0), [], 2, {})
