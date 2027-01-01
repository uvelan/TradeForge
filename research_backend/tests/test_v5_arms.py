import pytest

from scripts.model_evaluation.arms import Cell, Observation, evaluate


@pytest.mark.parametrize("market", ["INDIA", "FX"])
def test_no_arm_or_missed_opportunity_can_be_excluded(market):
    fx = market == "FX"
    c = Cell(
        venue="FX" if fx else "NSE",
        instrument="test",
        session="one",
        horizon="session" if fx else "intraday",
        cutoff_ms=60,
        block="one",
    )
    grid = (c, c.model_copy(update={"session": "second"}))
    pins = dict.fromkeys(["data", "config"] + (["FX"] if fx else ["L1", "L2", "S1", "I1"]), "f" * 64)
    rows = tuple(
        Observation(
            cell=cell,
            arm=a,
            state="unavailable" if a == "D" else "no_trigger" if a == "A" else "candidate",
            origins=() if a in "AD" else ("seen",),
            cost=i,
            net=None if a == "D" else i,
            receipt=str(i) * 64,
            latency_ms=i,
            calls=0,
        )
        for cell in grid
        for i, a in enumerate("ABCDE")
    )
    truth = {cell: ("seen", "missed") for cell in grid}

    def report(tape=rows, reg=pins):
        return evaluate(market, grid, tape, truth, reg)

    result = report()
    assert result["status"] == "HOLD" and result["unavailable"] == ["D"]
    assert result["pairs"]["AB"]["blocks"] == 1 and result["pairs"]["DE"]["unpaired"] == 2
    assert result["missed_by_all"] == 2 and result["arms"]["A"]["missed"] == 4
    assert report(rows[::-1]) == result
    for bad in (rows[:-1], rows + rows[:1], rows[1:] + rows[-1:]):
        with pytest.raises(ValueError):
            report(bad)
    with pytest.raises(ValueError):
        report(reg={"data": "a" * 64})
    assert report(reg=pins | {"data": "0" * 64})["digest"] != result["digest"]
