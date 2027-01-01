import pytest

from scripts.research_release import Finding, Manifest, Scope, Trial, disabled_release


def fixture():
    s = Scope(commit="1" * 40, tree="2" * 40, manifest="3" * 64, disabled=True, risk="4" * 64)
    names = ("linux", "windows", "research", "load", "package", "recovery", "private", "performance")
    cases = tuple(
        f"{prefix}{n + 1:02d}" for prefix, count in (("R", 19), ("E", 22), ("A", 18), ("N", 24)) for n in range(count)
    )
    cases += tuple(f"{prefix}{n + 1}" for prefix, count in (("SAFE", 6), ("EV", 8), ("C", 3)) for n in range(count))
    m = Manifest(
        scope=s,
        cases=cases,
        capabilities=tuple(f"cap{i}" for i in range(17)),
        findings=("f",),
        reviewers=("x", "y"),
        expected=tuple((k, ("job",)) for k in names),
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
            artifact=f"{i + 1:064x}",
            passed=("job",),
            missing=(),
            failed=(),
            skipped=(),
        )
        for name in names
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
