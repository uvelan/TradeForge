"""Adversarial synthetic cases found during independent review."""

from dataclasses import replace

import pytest

from research_backend.app.india33 import study as s
from research_backend.app.india33 import study_replay as replay
from research_backend.tests.test_india33_study import CHECKS, DAY, NOW, START, family, panel, review


@pytest.mark.parametrize("author", ["  Safety-Reviewer ", "RESEARCH reviewer", "coorDInator\t", "Ｓafety-reviewer"])
def test_author_role_aliases(tmp_path, author):
    registry = s.StudyRegistry.create(tmp_path / "india33-rehearsal")
    with pytest.raises(ValueError):
        registry.register(family(replace(panel(), author=author)))


@pytest.mark.parametrize("fault", ["compressed", "orphan", "overnight"])
def test_calendar_and_enrollment_rejected_before_reservation(tmp_path, fault):
    registry = s.StudyRegistry.create(tmp_path / "india33-rehearsal")
    p = panel()
    if fault == "compressed":
        units = tuple((START + 2 * i, START + 2 * i + 1) for i in range(100))
        parents = tuple(
            replace(row, decision_ms=a, start_ms=a, end_ms=b) for row, (a, b) in zip(p.parents, units, strict=True)
        )
        p = replace(p, parents=parents, partitions=s.shards(parents), units=units)
    elif fault == "orphan":
        p = replace(p, units=(p.units[0], *((a + 2, b + 2) for a, b in p.units[1:])))
    else:
        p = replace(p, units=(*p.units[:-1], (p.units[-1][0], p.units[-1][1] + DAY)))
    f = family(p)
    with pytest.raises(ValueError):
        registry.register(f)
    assert registry.state(f) == "UNKNOWN"
    assert registry.replay(f, NOW) == "HOLD"


@pytest.mark.parametrize(
    "changes",
    [
        {"independent_blocks": (float("nan"), float("nan"))},
        {"independent_blocks": (5,)},
        {"independent_blocks": None},
        {"independent_blocks": (6, 5.0)},
        {"independent_blocks": (-1, 6)},
        {"regimes": float("nan")},
        {"regimes": True},
        {"regimes": -1},
        {"complete": 1},
        {"cost_breach": None},
        {"breach": 0},
        {"exposure_breach": ""},
        {"turnover": "unverified"},
        {"fees_bp": True},
        {"exposure": float("inf")},
    ],
)
def test_malformed_attestations_do_not_pass(changes):
    control = [-10 if i % 20 == 1 else 2 for i in range(100)]
    trial = [x + 2 for x in control]
    result = s.qualify(panel(), control, trial, replace(CHECKS, **changes), actual_coverage=((100, 100),))
    assert result["verdict"] == "HOLD"


def test_forged_price_and_consistently_rebuilt_accounts(tmp_path, monkeypatch):
    registry = s.StudyRegistry.create(tmp_path / "india33-rehearsal")
    f = family()
    registry.register(f)
    registry.review(f, review(f), NOW)

    def changed_job(family):
        p = family.panels[0]
        quotes = replay._evidence(p)
        quotes[0]["ask"] = 28000 if quotes[0]["ask"] != 28000 else 28001
        return {"intraday": replay._panel_output(p, quotes)}

    monkeypatch.setattr(s, "_synthetic_job", changed_job)
    assert registry.replay(f, NOW) == "HOLD"
    assert registry.state(f) == "SPENT"
    assert registry.validate(f, "intraday", NOW) is None
