import pytest

from scripts.research_release import (
    CAPABILITIES,
    CASES,
    JOBS,
    Finding,
    Manifest,
    Scope,
    Trial,
    disabled_release,
    manifest_digest,
)


def fixture():
    s = Scope(
        commit="1" * 40, tree="2" * 40, manifest=manifest_digest(("f",), ("x", "y")), disabled=True, risk="4" * 64
    )
    m = Manifest(
        scope=s,
        cases=tuple(CASES),
        capabilities=CAPABILITIES,
        findings=("f",),
        reviewers=("x", "y"),
        expected=tuple(JOBS.items()),
    )
    f = Finding(
        scope=s,
        key="f",
        owner="owner",
        reviewer="x",
        reproducer=s.manifest,
        change=s.manifest,
        checks=s.manifest,
        state="fixed",
    )
    trials = tuple(
        Trial(
            scope=s,
            workflow=name,
            run=i + 1,
            artifact=f"{10 * group + i + 1:064x}",
            passed=JOBS[name],
            effective_input={"load": "all", "windows": "extended-compare"}.get(name, "default"),
            missing=(),
            failed=(),
            skipped=(),
        )
        for group, name in enumerate(JOBS)
        for i in range(3 if name in ("windows", "performance") else 1)
    )
    return dict(
        manifest=m,
        findings=(f,),
        signoffs=dict.fromkeys(m.reviewers, s),
        trials=trials,
        cases=dict.fromkeys(m.cases, s),
        capabilities=dict.fromkeys(m.capabilities, s),
        risk=s.risk,
    )


def test_gate_requires_all_evidence_and_never_enables():
    args = fixture()
    assert disabled_release(**args) == "DISABLED_ONLY"
    s = args["manifest"].scope
    stale = s.model_copy(update={"commit": "5" * 40})
    runs = args["trials"]
    f = args["findings"][0]
    for changes in [
        dict(risk="1" * 64),
        dict(cases={}),
        dict(capabilities={}),
        dict(signoffs={"x": s, "y": stale}),
        dict(findings=()),
        dict(findings=(f.model_copy(update={"owner": "x"}),)),
        dict(findings=(f.model_copy(update={"state": "acknowledged"}),)),
        dict(findings=(f.model_copy(update={"scope": stale}),)),
        dict(trials=runs[:-1]),
        dict(trials=runs[1:]),
        dict(trials=runs + runs[:1]),
        dict(trials=(runs[0].model_copy(update={"skipped": ("extra",)}),) + runs[1:]),
        dict(trials=(runs[0].model_copy(update={"scope": stale}),) + runs[1:]),
    ]:
        with pytest.raises(ValueError):
            disabled_release(**(args | changes))


def test_no_case_capability_or_artifact_substitution():
    args = fixture()
    m = args["manifest"]
    for field in ("cases", "capabilities"):
        forged = ("unknown", *getattr(m, field)[1:])
        with pytest.raises(ValueError):
            disabled_release(
                **(args | {"manifest": m.model_copy(update={field: forged}), field: dict.fromkeys(forged, m.scope)})
            )
    runs = args["trials"]
    another = runs[1].model_copy(update={"run": 400})
    with pytest.raises(ValueError):
        disabled_release(**(args | {"trials": runs + (another,)}))
    with pytest.raises(ValueError):
        disabled_release(**(args | {"manifest": m.model_copy(update={"expected": tuple((w, ("job",)) for w in JOBS)})}))


@pytest.mark.parametrize("name", ["load", "windows"])
def test_partial_workflow_with_same_job_names_is_insufficient(name):
    args = fixture()
    partial = tuple(
        t.model_copy(update={"effective_input": "default"}) if t.workflow == name else t for t in args["trials"]
    )
    with pytest.raises(ValueError):
        disabled_release(**(args | {"trials": partial}))
