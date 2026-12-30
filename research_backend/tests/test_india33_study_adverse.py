"""Additional synthetic adverse cases for blind enrollment and the review boundary."""

from dataclasses import replace

import pytest

from research_backend.app.india33 import study as s
from research_backend.app.india33.study_contract import digest
from research_backend.tests.test_india33_study import DAY, NOW, PLAN, START, family, panel, review


@pytest.mark.parametrize("size", [43, 10001])
def test_no_greedy_deletion_or_single_shard_ceiling(tmp_path, size):
    r = s.StudyRegistry.create(tmp_path / "india33-rehearsal")
    p = panel(n=size)
    # The 43-row synthetic fixture has 18 overlapping siblings and 25 distinct
    # decision times. Neither these nor later shards may be silently discarded.
    parents = tuple(
        replace(p.parents[i // 2 if i < 36 else i - 18], issuer=f"issuer-{i}", routes=(("NSE", f"N-{i}"),))
        for i in range(size)
    )
    p = replace(p, parents=parents, partitions=s.shards(parents))
    f = replace(
        family(p),
        end_ms=START + (size + 1) * DAY,
        maturity_ms=START + (size + 2) * DAY,
        expiry_ms=START + (size + 3) * DAY,
    )
    assert r.register(f) == digest(f)
    if size == 43:
        assert len({parent.decision_ms for parent in parents}) == 25
    else:
        assert [index for index, _ in p.partitions] == [0, 1]
    assert r.state(f) == "RESERVED"


def test_training_only_alternative_and_power():
    # A constant loss series has no whole independently supported tail units.
    training = [(-10, -8)] * 100
    with pytest.raises(ValueError):
        s.training_power(PLAN, training, 100, ((100, 100),))
    p = replace(PLAN, tail_gain_bp=2)
    estimate = s.training_power(p, training, 100, ((100, 100),))
    assert estimate.joint_successes == 0
    assert not s.feasible(replace(panel(), plan=p, feasibility=estimate))
    with pytest.raises(ValueError):
        s.check_plan(replace(PLAN, dependence=2))
    with pytest.raises(ValueError):
        s.check_plan(replace(PLAN, objective="choose-after-read"))


def test_disjoint_independence_and_no_simulated_promotion(tmp_path):
    r = s.StudyRegistry.create(tmp_path / "india33-rehearsal")
    intraday = replace(family(panel(n=99)), end_ms=START + 100 * DAY)
    r.register(intraday)
    swing = panel("swing")
    shift = 101 * DAY
    parents = tuple(
        replace(p, decision_ms=p.decision_ms + shift, start_ms=p.start_ms + shift, end_ms=p.end_ms + shift)
        for p in swing.parents
    )
    swing = replace(
        swing,
        parents=parents,
        partitions=s.shards(parents),
        units=tuple((a + shift, b + shift) for a, b in swing.units),
    )
    f = replace(family(swing), trial="swing-family", start_ms=START + shift)
    r.register(f)
    r.review(f, review(f), NOW)
    assert r.replay(f, NOW, rights=False) == "HOLD"
    assert r.replay(f, f.expiry_ms) == "HOLD"
    assert r.state(f) == "RESERVED"
    ref = r.replay(f, NOW)
    assert ref != "HOLD" and r.state(intraday) == "RESERVED"
    output = r.validate(f, "swing", NOW)
    assert output["qualification"]["verdict"] == "HOLD"
    research = review(f, reviewer="research-reviewer", role="research", output_digest=ref)
    with pytest.raises(ValueError):
        r.review(f, research, NOW)
    with pytest.raises(ValueError):
        r.review(f, replace(research, verdict="HOLD", output_digest=digest("other")), NOW)
    r.review(f, replace(research, verdict="HOLD"), NOW)
    assert r.decision(f, "swing", NOW) == "HOLD"


def test_pinned_synthetic_replay_path(tmp_path):
    registry = s.StudyRegistry.create(tmp_path / "india33-rehearsal")
    f = family()
    registry.register(f)
    registry.review(f, review(f), NOW)
    ref = registry.replay(f, NOW)
    assert ref != "HOLD"
    out = registry.validate(f, "intraday", NOW)
    baseline = out["arms"]["time-only"]
    account = out["accounts"]["time-only"]
    assert out["job"] == s.JOB and out["synthetic"]
    assert baseline[0]["status"] == "priced" and baseline[2]["status"] == "no-fill"
    assert baseline[48]["status"] == "open"
    assert out["portfolio"]["time-only"][48:] == [None] * 52
    assert account["ending_paise"] is None and account["unresolved"]
    assert len(account["records"]) == 100
    first = account["records"][0]
    assert first["parent"] == digest(["intraday", f.panels[0].parents[0]])
    quote = out["evidence"][0]
    assert first["fees_paise"] > 0
    assert first["balance_paise"] == 100000 + quote["bid_move"] - quote["spread"] - first["fees_paise"]
    assert out["attribution"]["trial"]["lower_bp"] is None
    assert out["accounts"]["no-action"]["ending_paise"] == 100000
    assert all(item["verdict"] == "HOLD" for item in out["judgments"].values())
    assert registry.replay(f, NOW) == ref
    assert all(r["units"] == 0 for r in s.demo().values())


def test_changed_synthetic_account_withholds_output(tmp_path, monkeypatch):
    registry = s.StudyRegistry.create(tmp_path / "india33-rehearsal")
    f = family()
    registry.register(f)
    registry.review(f, review(f), NOW)
    original = s._synthetic_job

    def corrupt(family):
        out = original(family)
        out["intraday"]["accounts"]["time-only"]["fees_paise"] = 0
        return out

    monkeypatch.setattr(s, "_synthetic_job", corrupt)
    assert registry.replay(f, NOW) == "HOLD"
    assert registry.state(f) == "SPENT"
    assert registry.validate(f, "intraday", NOW) is None
