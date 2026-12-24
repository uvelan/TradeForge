import pytest
from scripts.overnight_model import fit, vote


def rows():
    for i in range(50):
        facts = dict(side="BUY", high=120, low=100, spread=2, close_ms=i*1000,
                     bars=[{}, dict(open=100, close=80 if i % 2 else 120), dict(open=90, close=95)])
        yield dict(at=i*1000, closed_ms=i*1000+300, ref=str(i), net=-10 if i%2 else 20, facts=facts)


def test_purged_chronology_and_future_invariance():
    data = list(rows())
    data[0]["closed_ms"] = 40000
    model = fit(reversed(data), 50000)
    assert model["train"] == 39 and model["validation"] == 10
    data[42]["net"] *= -1
    assert fit(data, 50000)["coef"] == model["coef"]
    assert fit(data+[dict(data[0], ref="future", closed_ms=50000)], 50000) == fit(data, 50000)
    assert vote(model, data[1], 1200)["reason"] == "UNAVAILABLE"
    live = dict(data[0], at=51000, facts=dict(data[0]["facts"], close_ms=51000))
    assert vote(model, live, 51005)["verdict"] == "PASS"
    assert vote(model, live, 111000)["reason"] == "EXPIRED"
    assert vote(dict(model,coef=[float("nan")]*5),live,51005)["reason"] == "UNAVAILABLE"


def test_sparse_and_duplicate_data_cannot_authorize():
    data = list(rows())
    assert vote(fit([],0),data[1],1200)["error"] == "UNAVAILABLE"
    with pytest.raises(ValueError, match="Duplicate"):
        fit(data+data,50000)
