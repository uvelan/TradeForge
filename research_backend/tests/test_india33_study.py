"""Synthetic rehearsal only. No external source or historical holdout is opened."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from research_backend.app.india33 import study as s
from research_backend.app.india33.study_contract import (
    DEFAULT_GRAPH,
    GRAPHS,
    PAIRED_GRAPH,
    Checks,
    Family,
    Feasibility,
    Opportunity,
    Outcome,
    Panel,
    Plan,
    Review,
    digest,
)

DAY = 86400000
START = 2_000_000_000_000
NOW = START + 3000 * DAY
PLAN = Plan("intraday", "improvement", 1, 1, 47, 16, 100, 1.0)
CHECKS = Checks(True, False, False, False, (6, 6), 2, 0.25, 2.0, 0.5)


def panel(horizon="intraday", n=100):
    plan = replace(PLAN, horizon=horizon)
    span = 20 if horizon == "swing" else 1
    units = tuple((START + i * span * DAY, START + ((i + 1) * span - 1) * DAY + 1) for i in range(n))
    parents = tuple(Opportunity("issuer", a, "test", (("NSE", "N"), ("BSE", "B")), a, b) for a, b in units)
    blind = Feasibility(digest("training"), n, ((n, n),), 80, digest(plan))
    return Panel(
        plan,
        "author",
        digest(horizon),
        (s.RULES[horizon][1], "trial", "no-action"),
        ("discarded",),
        parents,
        s.shards(parents),
        blind,
        units,
    )


def family(*panels, graph=DEFAULT_GRAPH):
    return Family(
        "exercise",
        "synthetic",
        "v1",
        graph,
        s.JOB,
        digest("protocol"),
        START,
        NOW - 2,
        NOW - 1,
        NOW + DAY,
        panels or (panel(),),
    )


def review(f, index=0, **updates):
    p = f.panels[index]
    return replace(
        Review(
            digest(f), p.plan.horizon, p.candidate_digest, "safety-reviewer", "safety", "PASS", digest("receipts"), NOW
        ),
        **updates,
    )


@pytest.fixture
def registry(tmp_path):
    return s.StudyRegistry.create(tmp_path / "india33-rehearsal")


def test_scope_and_graph(tmp_path):
    assert len(GRAPHS) == 5
    with pytest.raises(ValueError):
        s.StudyRegistry.create(tmp_path / "operational")
    path = tmp_path / "india33-rehearsal"
    with pytest.raises(ValueError):
        s.StudyRegistry(path)
    r = s.StudyRegistry.create(path)
    with pytest.raises(ValueError):
        s.StudyRegistry(path, PAIRED_GRAPH)
    with pytest.raises(ValueError):
        r.register(family(panel("swing"), panel()))
    with pytest.raises(ValueError):
        r.register(replace(family(), feed="live"))
    with pytest.raises(ValueError):
        r.register(replace(family(), start_ms=0))


def test_aliases_overlap_and_frozen_shards(registry):
    f = family()
    registry.register(f)
    with pytest.raises(ValueError):
        registry.register(replace(f, trial="different", feed="SYNTHETIC-ALIAS", vintage="v2"))
    with pytest.raises(ValueError):
        registry.register(replace(family(panel("swing")), trial="new-horizon"))
    assert registry.replay(replace(f, vintage="changed"), NOW) == "HOLD"
    assert registry.replay(f, NOW) == "HOLD"
    assert registry.validate(f, "intraday", NOW) is None


def test_many_overlapping_parents_and_calendar_embargo(registry):
    p = panel()
    parents = tuple(replace(p.parents[0], issuer=str(i)) for i in range(10001))
    assert [i for i, _ in s.shards(parents)] == [0, 1]
    with pytest.raises(ValueError):
        registry.register(family(replace(p, parents=parents, partitions=s.shards(parents)[:1])))
    duplicate = replace(parents[0], routes=(("NSE", "N"), ("NSE", "N")))
    with pytest.raises(ValueError):
        registry.register(family(replace(p, parents=(duplicate,), partitions=s.shards((duplicate,)))))
    calendar = (1, 2, 5, 6, 10, 11, 12)
    assert s.session_end(calendar, 2, 3) == 6
    assert s.purge(calendar, 11, 2, ((1, 2), (2, 6), (1, None), (1, 10))) == ((0,), (1, 2, 3))
    with pytest.raises(ValueError):
        s.purge(calendar, 11, 2, ((1, None),))


@pytest.mark.parametrize(
    "changes",
    [
        {"reviewer": "author"},
        {"reviewer": "coordinator"},
        {"candidate_digest": digest("stale")},
        {"family_digest": digest("other")},
        {"signed_ms": NOW + 1},
        {"role": "research"},
    ],
)
def test_review_denials(registry, changes):
    f = family()
    registry.register(f)
    with pytest.raises(ValueError):
        registry.review(f, review(f, **changes), NOW)
    assert registry.replay(f, NOW) == "HOLD"


def test_pre_read_and_revoke(registry):
    f = family(panel(n=99))
    registry.register(f)
    registry.review(f, review(f), NOW)
    assert registry.replay(f, NOW) == "HOLD"
    assert registry.state(f) == "RESERVED"
    registry.revoke(f, "intraday", "safety")
    assert registry.replay(f, NOW) == "HOLD"


def test_shared_replay_once_and_invalidation(tmp_path):
    path = tmp_path / "india33-rehearsal"
    r = s.StudyRegistry.create(path, PAIRED_GRAPH)
    f = family(panel("swing"), panel(), graph=PAIRED_GRAPH)
    r.register(f)
    r.review(f, review(f), NOW)
    assert r.replay(f, NOW) == "HOLD"
    assert r.state(f) == "RESERVED"
    r.review(f, review(f, 1), NOW)
    assert r.replay(f, NOW, actor="validator") == "HOLD"
    assert r.replay(f, NOW - 1) == "HOLD"
    with ThreadPoolExecutor(4) as pool:
        refs = list(pool.map(lambda _: s.StudyRegistry(path, PAIRED_GRAPH).replay(f, NOW), range(8)))
    output = r.validate(f, "swing", NOW)
    assert output["denominator"] == 100
    assert set(refs) - {"HOLD"} == {output["completion"]}
    assert r.replay(f, NOW) == output["completion"]
    assert r.validate(f, "ownership", NOW) is None
    assert r.decision(f, "swing", NOW) == "HOLD"
    r.revoke(f, "intraday", "safety")
    assert r.validate(f, "swing", NOW) is None
    assert r.replay(f, NOW) == "HOLD"


@pytest.mark.parametrize("fault", ["crash", "incomplete", "revoked"])
def test_spent_survives_restart(registry, monkeypatch, fault):
    f = family()
    registry.register(f)
    registry.review(f, review(f), NOW)
    original = s._synthetic_job

    def fail(family):
        if fault == "crash":
            raise RuntimeError("crash")
        if fault == "revoked":
            registry.revoke(f, "intraday", "safety")
            return original(family)
        return {}

    monkeypatch.setattr(s, "_synthetic_job", fail)
    assert registry.replay(f, NOW) == "HOLD"
    reopened = s.StudyRegistry(registry.directory)
    assert reopened.state(f) == "SPENT"
    assert reopened.replay(f, NOW) == "HOLD"
    assert reopened.validate(f, "intraday", NOW) is None


def test_older_registry_image_cannot_reopen_reserved_period(registry):
    f = family()
    registry.register(f)
    saved = registry.path.read_bytes()
    registry.review(f, review(f), NOW)
    assert registry.replay(f, NOW) != "HOLD"
    registry.path.write_bytes(saved)
    with pytest.raises(ValueError):
        s.StudyRegistry(registry.directory)


def test_denominator_bounds_and_inconclusive():
    base = [Outcome("no-fill")] * 102
    trial = [Outcome("priced", 1)] * 100
    unknown = Outcome("open")
    a = s.paired(base, [*trial, unknown, unknown])
    assert a["matched"] == 100 and a["lower_bp"] is None and a["outstanding"] == 2
    b = s.paired(base, [*trial, Outcome("settled", -100), Outcome("settled", -100)])
    assert b["lower_bp"] == pytest.approx(-100 / 102)
    assert s.paired([Outcome("abstain", fees_bp=1)], [Outcome("no-fill")])["lower_bp"] == 1
    bounded = Outcome("missing", lower_bp=-2, upper_bp=4, evidence_digest=digest("obligation"))
    assert s.paired([bounded], [bounded])["lower_bp"] == -6
    with pytest.raises(ValueError):
        s.paired(base, trial)


def test_feasibility_joint_power_and_protection():
    assert not s.feasible(panel(n=99))
    assert not s.feasible(replace(panel(), feasibility=replace(panel().feasibility, joint_successes=79)))
    assert s.feasible(panel())
    assert not s.clears(PLAN, 0.2, 15)
    protect = replace(PLAN, objective="protection")
    assert not s.clears(protect, 0.2, 0.08)
    assert s.clears(protect, 0.2, 0.12)
    assert s.tail([-7] + [0] * 9, 1) == (7, 0)
    assert s.tail([-2] * 100, 1)[1] == 0
    for floor in (0, 1):
        assert s.bounds(protect, [-floor] * 100, [1] * 100, 1) is None
    assert all(v["verdict"] == "HOLD" and not v["enabled"] for v in s.demo().values())
    json.dumps(s.demo(), allow_nan=False)


def test_paired_blocks_and_hard_vetoes():
    baseline = [-10 if i % 20 == 1 else 2 for i in range(100)]
    trial = [v + 2 for v in baseline]
    lower, tail_lower = s.bounds(PLAN, baseline, trial, 2)
    assert lower == 2 and 0 <= tail_lower <= 2
    assert s.qualify(panel(), baseline, trial, CHECKS, actual_coverage=((100, 100),))["verdict"] == "PASS"
    assert s.qualify(panel(), baseline, trial, CHECKS)["verdict"] == "HOLD"
    assert s.qualify(panel(), baseline, [-2] * 100, CHECKS)["verdict"] == "FAIL"
    assert s.qualify(panel(), baseline, trial, replace(CHECKS, complete=False))["verdict"] == "HOLD"
    assert s.qualify(panel(), [], [], replace(CHECKS, breach=True))["verdict"] == "FAIL"


@pytest.mark.parametrize("loss", [-10000, -9500])
def test_positive_average_cannot_mask_ruin_or_compounded_loss(loss):
    baseline = [loss if i % 20 == 1 else 600 for i in range(100)]
    trial = [loss if i % 20 == 1 else 610 for i in range(100)]
    assert sum(trial) > 0
    result = s.qualify(panel(), baseline, trial, CHECKS, actual_coverage=((100, 100),))
    assert result["verdict"] == "FAIL" and not result["enabled"]


def test_intraday_opportunity_cannot_cross_registered_unit():
    p = panel()
    s._check_family(family(p), DEFAULT_GRAPH)
    for start in (p.parents[0].start_ms, p.parents[1].start_ms):
        parents = (replace(p.parents[0], start_ms=start, end_ms=p.parents[1].end_ms), *p.parents[1:])
        changed = replace(p, parents=parents, partitions=s.shards(parents))
        with pytest.raises(ValueError, match="stale"):
            s._check_family(family(changed), DEFAULT_GRAPH)
