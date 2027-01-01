import pytest

from scripts.model_evaluation import Design, Observation, holm, retrieve
from scripts.model_evaluation.forex import audit as audit_fx
from scripts.model_evaluation.india import audit


def trial(venue):
    d = Design(
        venue=venue,
        strategy="a" * 64,
        prompt="b" * 64,
        baseline="c" * 64,
        code="d" * 64,
        costs="e" * 64,
        features=("spread",),
        vintage="f" * 64,
        finalist="0" * 64,
        attempts=tuple(f"{i:064x}" for i in range(20)),
        objective="binary",
        horizon_ms=1,
        embargo_ms=2,
        train_end=10,
        tune_end=20,
        calibration_end=30,
        minimum_blocks=8,
        min_net_minor=1,
        tolerance_minor=0,
        alpha_ppm=50000,
        power_ppm=900000,
    )

    def item(i):
        return Observation(
            venue=venue,
            origin=str(i),
            block=str(i),
            start=i,
            available=i + 1,
            cutoff=i + 2,
            label_end=i + 3,
            resolved=i + 4,
            probability_ppm=750000,
            positive=True,
            cost=2,
            incumbent_net=3,
            challenger_net=5,
            safety_loss=0,
        )

    return d, ((item(4),), (item(14),), (item(24),), tuple(item(i) for i in range(34, 94, 10)))


@pytest.mark.parametrize("market,run", [("NSE", audit), ("BSE", audit), ("FX", audit_fx)])
def test_blocked_family(tmp_path, market, run):
    d, folds = trial(market)
    result = run(d, folds, 100, tmp_path)
    assert result["brier"] == 0.0625 and result["cost"] == 12 and result["covered"] == result["population"] == 6
    assert result["raw"] < 0.05 < result["adjusted"]
    assert result["status"] == "HOLD" and result["reasons"] == ("underpowered", "inconclusive")
    with pytest.raises(FileExistsError):
        run(d.model_copy(update={"finalist": d.attempts[1]}), folds, 100, tmp_path)


@pytest.mark.parametrize(
    "change",
    [
        dict(block="4"),
        dict(origin="14"),
        dict(available=37),
        dict(start=32),
        dict(venue="FX"),
        dict(resolved=101),
        dict(label_end=38),
        dict(probability_ppm=True),
    ],
)
def test_failures_also_consume_the_window(tmp_path, change):
    d, folds = trial("NSE")
    with pytest.raises(ValueError):
        audit(d, folds[:3] + ((folds[-1][0].model_copy(update=change),),), 100, tmp_path)
    with pytest.raises(FileExistsError):
        audit(d, folds, 100, tmp_path)


def test_unresolved_episode_and_multiplicity():
    _, folds = trial("NSE")
    assert retrieve(folds[0], "NSE", 7) == ()
    assert retrieve(folds[0], "FX", 8) == ()
    assert retrieve(folds[0], "NSE", 8) == folds[0]
    assert holm([0.03, 0.01, 0.04]) == pytest.approx((0.06, 0.03, 0.06))


def test_cost_and_quality_gates(tmp_path):
    d, folds = trial("BSE")
    last = folds[-1][-1].model_copy(update=dict(probability_ppm=None, safety_loss=1))
    report = audit(d, folds[:3] + ((last,),), 100, tmp_path)
    assert "safety" in report["reasons"] and "missing_forecast" in report["reasons"] and report["brier"] is None


def test_renamed_or_reordered_holdout_is_spent(tmp_path):
    d, folds = trial("NSE")
    audit(d, folds, 100, tmp_path)
    copied = tuple(r.model_copy(update={"origin": "alternate" + r.origin}) for r in reversed(folds[-1]))
    for i, rows in enumerate((copied, copied[:1]), 1):
        other = d.model_copy(update={"vintage": str(i) * 64, "finalist": d.attempts[i]})
        with pytest.raises(FileExistsError):
            audit(other, folds[:3] + (rows,), 100, tmp_path)


@pytest.mark.parametrize("subset", [False, True])
def test_shifted_decision_clock_cannot_reuse_adjudicated_event(tmp_path, subset):
    d, folds = trial("NSE")
    audit(d, folds, 100, tmp_path)
    shifted = tuple(tuple(row.model_copy(update={"cutoff": row.available}) for row in group) for group in folds)
    if subset:
        shifted = shifted[:-1] + (shifted[-1][-1:],)
    alternate = d.model_copy(update={"vintage": "9" * 64, "finalist": d.attempts[1], "horizon_ms": 2})
    with pytest.raises(FileExistsError, match="origin-"):
        audit(alternate, shifted, 100, tmp_path)
