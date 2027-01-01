import pytest
from test_v5_fx_collect import batch
from test_v5_fx_identity import fact
from test_v5_fx_investigation import Trial

from research_backend.app.forex_evidence import Exposure
from research_backend.app.fx_news import evaluation as fx
from research_backend.app.fx_news.read import project
from research_backend.app.research_agent import digest
from scripts.model_evaluation import Design
from scripts.model_evaluation.arms import Cell


def plan():
    pin = digest(["FX-fixture"])
    return Design(
        venue="FX",
        strategy=pin,
        prompt=pin,
        baseline=pin,
        code=fx.version(),
        costs=pin,
        features=("spread", "peer"),
        vintage=digest("sealed"),
        finalist=pin,
        attempts=(pin,),
        objective="binary",
        horizon_ms=60000,
        embargo_ms=60000,
        train_end=1,
        tune_end=100000,
        calibration_end=200000,
        minimum_blocks=50,
        min_net_minor=10,
        tolerance_minor=0,
        alpha_ppm=50000,
        power_ppm=800000,
    )


def replay(trial, early):
    t = trial.cut - int(early)
    cut = trial.snap.model_copy(update={"scope": trial.snap.scope.model_copy(update={"cutoff_ms": t})})
    view = project(
        trial.journal,
        cut,
        lambda _: trial.grant.model_copy(update={"snapshot": cut}),
        trial.clock,
        quotes=None if early else trial.quotes,
    )
    cell = Cell(venue="FX", instrument="EURUSD", session="London", horizon="session", cutoff_ms=t, block="Jan")
    control = fx.legacy(cell, trial.instrument, dict(trial.assessment, at_ms=t), ())
    model = fx.Fixture(evidence=digest(view.model_dump(mode="json")), verdict="keep", cost=1, latency_ms=10)
    exposure = Exposure(
        snapshot=cut,
        portfolio="demo",
        native_currency="USD",
        base_units=1000,
        quote_units=-1120,
        realized_minor=3,
        unrealized_minor=None,
        swap_minor=None,
        cost_minor=1,
    )
    return fx.Replay(
        control=control,
        view=view,
        structured=model,
        fixed=model,
        investigation=None if early else trial.run(),
        exposure=exposure,
        investigation_cost=2,
        investigation_latency_ms=50,
        quote_available_ms=t + 1 if early else t,
    )


def sealed():
    trial = Trial(position=5)
    t = trial.cut
    # Independent item published earlier, mapping verified only at the second decision.
    event = fact().event.model_copy(update={"series": "jobs"})
    delayed = fact(pos=5, ms=t - 50, committed_by_ms=t, mapped_ms=t, item="release", event=event)
    trial.journal.observe(trial.journal._current("USDofficial"), batch(scan="late", ms=t, pos=5, facts=(delayed,)))
    rows = tuple(replay(trial, early) for early in (True, False))
    grid = tuple(r.control.cell for r in rows)
    repaired = fx.origin(next(c for c in rows[-1].view.evidence.claims if c.id == "release"))
    truth = {grid[0]: (), grid[1]: (repaired, "missed_by_all")}
    return grid, rows, truth


def test_sealed_fx_trial_late_mapping_never_creates_control_or_early_discovery(tmp_path):
    grid, rows, truth = sealed()
    design = plan()
    registered = fx.pins(grid, rows, design)
    late = rows[-1].control
    settlement = fx.Settlement(
        cell=grid[1],
        arm="A",
        reference=late.receipt,
        resolved_ms=grid[1].cutoff_ms + 60000,
        native_currency="USD",
        portfolio="demo",
        net_minor=-3,
        cost_minor=2,
    )
    report = fx.evaluate(
        grid, rows, truth, design=design, registered=registered, registry=tmp_path, settlements=(settlement,)
    )
    assert report["status"] == "HOLD" and report["missed_by_all"] == 1
    assert report["arms"]["A"]["discovered"] == 0 and report["arms"]["B"]["discovered"] == 1
    assert report["arms"]["A"]["net_observed"] == -3
    assert report["arms"]["A"]["receipts"] == [r.control.receipt for r in rows]
    assert all(truth[grid[1]][0] not in o["origins"] for o in report["ledger"][0]["outputs"])
    assert report["native"][0]["delayed_quote"] and report["native"][1]["overlap"]
    assert report["native"][1]["movement"]["spread_change"] == 5
    assert report["native"][1]["account"]["quote_units"] == -1120
    assert set(report["pairs"]) == {"AB", "BC", "CD", "DE"}
    assert all(x["adjusted"] >= x["raw"] for x in report["pairs"].values())
    assert report["digest"] == digest({k: v for k, v in report.items() if k != "digest"})
    with pytest.raises(FileExistsError):
        fx.evaluate(grid, rows, truth, design=design, registered=registered, registry=tmp_path)


def test_configuration_lineage_and_other_market_rejected(tmp_path):
    grid, rows, truth = sealed()
    design = plan()
    registered = fx.pins(grid, rows, design)
    for changes in ({"code": "1" * 64}, {"venue": "NSE"}, {"prompt": "2" * 64}):
        with pytest.raises(ValueError):
            fx.evaluate(
                grid, rows, truth, design=design.model_copy(update=changes), registered=registered, registry=tmp_path
            )
    assert not list(tmp_path.iterdir())


def test_unavailable_fifth_arm_and_attempted_control_injection(tmp_path):
    grid, rows, truth = sealed()
    design = plan()
    registered = fx.pins(grid, rows, design)
    late = rows[-1]
    changed = late.model_copy(update={"control": late.control.model_copy(update={"origins": truth[grid[-1]]})})
    with pytest.raises(ValueError):
        fx.evaluate(grid, (rows[0], changed), truth, design=design, registered=registered, registry=tmp_path)
    report = fx.evaluate(grid, rows, truth, design=design, registered=registered, registry=tmp_path)
    assert "E" in report["unavailable"] and all(a["population"] == 2 for a in report["arms"].values())


def test_fx_vintage_alias_cannot_reopen_same_clock(tmp_path):
    grid, rows, truth = sealed()
    d = plan()

    def run(design):
        return fx.evaluate(grid, rows, truth, design=design, registered=fx.pins(grid, rows, design), registry=tmp_path)

    run(d)
    with pytest.raises(FileExistsError):
        run(d.model_copy(update={"vintage": "9" * 64}))


def test_post_run_events_cannot_reenter_by_changing_sessions(tmp_path):
    grid, rows, _ = sealed()
    for i, (cell, row) in enumerate(zip(grid, rows, strict=True)):
        cell = cell.model_copy(update={"session": f"session{i}"})
        control = row.control.model_copy(update={"cell": cell})
        empty = row.view.evidence.model_copy(update={"claims": ()})
        view = row.view.model_copy(update={"evidence": empty})
        fixed = row.fixed.model_copy(update={"evidence": digest(view.model_dump(mode="json"))})
        row = row.model_copy(
            update={"control": control, "view": view, "fixed": fixed, "structured": fixed, "investigation": None}
        )
        d = plan().model_copy(update={"vintage": str(i) * 64})
        reg = fx.pins((cell,), (row,), d)

        def run(c=cell, r=row, design=d, registered=reg):
            return fx.evaluate(
                (c,), (r,), {c: ("missed_by_all",)}, design=design, registered=registered, registry=tmp_path
            )

        if i:
            with pytest.raises(FileExistsError, match="origin-"):
                run()
        else:
            assert run()["missed_by_all"] == 1
