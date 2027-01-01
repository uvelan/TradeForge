import pytest
from test_research_tools_v5 import projected

from research_backend.app.market_evidence import Sample
from research_backend.app.market_evidence.forex import CHECKS as FX
from research_backend.app.market_evidence.forex import assess as forex
from research_backend.app.market_evidence.india import CHECKS as INDIA
from research_backend.app.market_evidence.india import assess as cash
from research_backend.app.research_tools.forex import Forex
from research_backend.app.research_tools.india import India

CONTROLS = {
    "A01": ((1, 0), (1, 1)),
    "A02": ((1, 800000, 1, 5, 3), (1, 2000000, 1, 5, 3)),
    "A03": ((100, 110, 99, 1), (100, 110, 109, 1)),
    "A04": ((20, 1, 5), (20, 15, 5)),
    "A05": ((20, 1, 0), (2, 2, 1)),
    "A06": ((3, 1, 0), (3, 0, 1)),
    "A07": ((51, 50), (48, 50)),
    "A08": ((0, 0, 0, 1), (1, 1, 1, 0)),
    "A09": ((100, 50, 2, 1), (100, 70, 1, 1)),
    "A10": ((90, 110, 100), (108, 110, 100)),
    "A11": ((1, 0, 1), (1, 1, 0)),
    "A12": ((90, 30, 1), (12, 30, 1)),
    "A13": ((45, 55, 50), (45, 48, 50)),
    "A14": ((2, 3, 1, 4, 1), (3, 3, 5, 4, 1)),
    "A15": ((1, 40, 17), (1, 16, 19)),
    "A16": ((1, 0, 0), (0, 1, 1)),
    "A17": ((1, 0, 0), (0, 1, 1)),
    "A18": ((3, 0, 0), (3, 1, 1)),
}


@pytest.mark.parametrize(
    "kind,checks,assess,case",
    [(kind, checks, fn, case) for kind, checks, fn in ((India, INDIA, cash), (Forex, FX, forex)) for case in checks],
)
def test_warning_and_normal_control(kind, checks, assess, case):
    s = projected(kind, next(iter(kind.tools))).request.snapshot
    before = s.model_dump_json()
    keys = checks[case][0].split()
    for metrics, state in zip(CONTROLS[case], ("warning", "clear"), strict=True):
        sample = Sample(snapshot=s, observation="tape", available_ms=30, metrics=tuple(zip(keys, metrics, strict=True)))
        assert assess(s, case, sample).state == state
        for change in ({"metrics": sample.metrics[1:]}, {"available_ms": 31}):
            assert assess(s, case, sample.model_copy(update=change)).state == "insufficient"
        with pytest.raises(ValueError):
            assess(s.model_copy(update={"profile": "other"}), case, sample)
    assert s.model_dump_json() == before
