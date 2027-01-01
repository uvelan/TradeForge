"""Validate a disabled build receipt. Never grants deployment or model authority."""

from typing import Literal

from pydantic import Field

from research_backend.app.contracts_v2 import ID, Record, Stamp
from scripts.model_evaluation import Digest


class Scope(Record):
    commit: str = Field(pattern="^[a-f0-9]{40}$")
    tree: str = Field(pattern="^[a-f0-9]{40}$")
    manifest: Digest
    disabled: Literal[True]
    risk: Digest


class Finding(Record):
    scope: Scope
    key: ID
    owner: ID
    reviewer: ID
    reproducer: Digest
    change: Digest
    checks: Digest
    state: Literal["fixed", "refuted", "open", "acknowledged"]


class Trial(Record):
    scope: Scope
    workflow: ID
    run: Stamp
    artifact: Digest
    passed: tuple[ID, ...]
    missing: tuple[ID, ...]
    failed: tuple[ID, ...]
    skipped: tuple[ID, ...]


class Manifest(Record):
    scope: Scope
    cases: tuple[ID, ...]
    capabilities: tuple[ID, ...]
    findings: tuple[ID, ...]
    reviewers: tuple[ID, ...]
    expected: tuple[tuple[ID, tuple[ID, ...]], ...]


def review(manifest, findings, signoffs):
    manifest = Manifest.model_validate(manifest)
    if (
        len(set(manifest.reviewers)) < 2
        or set(signoffs) != set(manifest.reviewers)
        or any(s != manifest.scope for s in signoffs.values())
    ):
        raise ValueError("Missing independent final signoff")
    rows = tuple(map(Finding.model_validate, findings))
    if sorted(row.key for row in rows) != sorted(set(manifest.findings)):
        raise ValueError("Missing or duplicated finding")
    for row in rows:
        if (
            row.owner == row.reviewer
            or row.reviewer not in signoffs
            or row.state not in ("fixed", "refuted")
            or row.scope != manifest.scope
        ):
            raise ValueError("Independent recheck required")


def disabled_release(manifest, findings, signoffs, trials, *, cases, capabilities, risk):
    m = Manifest.model_validate(manifest)
    review(m, findings, signoffs)
    expected = dict(m.expected)
    if len(expected) != len(m.expected) or set(expected) != {
        "linux",
        "windows",
        "research",
        "load",
        "package",
        "recovery",
        "private",
        "performance",
    }:
        raise ValueError("Incomplete CI manifest")
    if risk != m.scope.risk or len(set(m.cases)) != 100 or len(set(m.capabilities)) != 17:
        raise ValueError("Incomplete acceptance register")
    for verified, names in ((cases, m.cases), (capabilities, m.capabilities)):
        if set(verified) != set(names) or any(s != m.scope for s in verified.values()):
            raise ValueError("Stale or incomplete evidence")
    runs = set()
    passed = {k: 0 for k in expected}
    for raw in trials:
        t = Trial.model_validate(raw)
        if t.scope != m.scope or not t.run or (t.workflow, t.run) in runs or t.workflow not in expected:
            raise ValueError("Duplicate or foreign run")
        runs.add((t.workflow, t.run))
        if not t.passed or t.skipped or t.missing or t.failed or sorted(t.passed) != sorted(set(expected[t.workflow])):
            raise ValueError("Incomplete job evidence")
        passed[t.workflow] += 1
    if any(n < (3 if k in ("windows", "performance") else 1) for k, n in passed.items()):
        raise ValueError("Insufficient trials")
    return "DISABLED_ONLY"
