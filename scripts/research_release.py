"""Validate a disabled build receipt. Never grants deployment or model authority."""

from typing import Literal

from pydantic import Field

from research_backend.app.contracts_v2 import ID, Record, Stamp
from research_backend.app.research_agent import digest
from scripts.model_evaluation import Digest
from scripts.research_matrix import CASES

CAPABILITIES = tuple(
    [
        "API compatibility",
        "Data lifecycle",
        "Forex terminal",
        "Forex Lab",
        "India listed cash",
        "India campaign",
        "India strategies",
        "India ownership",
        "Intelligence",
        "LLM and MCP",
        "Learning",
        "Risk and controls",
        "Portfolio and accounting",
        "Frontend",
        "Operations",
        "Optional tools",
        "Unclassified and mixed scope",
    ]
)
JOBS = {
    k: tuple(v)
    for k, v in {
        "linux": [
            "linux (backend)",
            "linux (backend-1)",
            "linux (backend-2)",
            "linux (backend-3)",
            "linux (backend-4)",
            "linux (backend-5)",
            "linux (browser-1)",
            "linux (browser-2)",
            "linux (browser-3)",
            "linux (browser-4)",
            "linux (browser-5)",
            "linux (browser-6)",
            "linux (browser-7)",
            "linux (browser-8)",
            "linux (build-and-restart)",
            "linux (recording)",
            "linux (replay)",
        ],
        "windows": [
            "parity",
            "regression (backend-0)",
            "regression (backend-1)",
            "regression (backend-2)",
            "regression (backend-3)",
            "regression (backend-4)",
            "regression (backend-5)",
            "regression (browser-1)",
            "regression (browser-2)",
            "regression (browser-3)",
            "regression (recording)",
            "regression (replay)",
            "regression (smoke)",
            "verify",
        ],
        "research": ["cross-check"],
        "load": ["load"],
        "package": ["package"],
        "recovery": ["INDIA-restore", "FX-restore", "owner-fence", "withdrawal", "peer-stop", "independent-witness"],
        "performance": ["10-issuers", "200-issuers", "500-issuers", "FX-burst"],
        "private": ["T10", "paired", "midnight", "dual-reference", "legacy-reviewed"],
    }.items()
}


def manifest_digest(findings, reviewers):
    return digest([CASES, CAPABILITIES, JOBS, sorted(findings), sorted(reviewers)])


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
    caller: Literal[".github/workflows/windows-repeat.yml"] | None = None
    run: Stamp
    artifact: Digest
    passed: tuple[str, ...]
    effective_input: Literal["all", "extended-compare", "default"]
    missing: tuple[ID, ...]
    failed: tuple[ID, ...]
    skipped: tuple[ID, ...]


class Manifest(Record):
    scope: Scope
    cases: tuple[ID, ...]
    capabilities: tuple[str, ...]
    findings: tuple[ID, ...]
    reviewers: tuple[ID, ...]
    expected: tuple[tuple[ID, tuple[str, ...]], ...]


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
    if (
        m.scope.manifest != manifest_digest(m.findings, m.reviewers)
        or tuple(CASES) != m.cases
        or m.capabilities != CAPABILITIES
        or dict(m.expected) != JOBS
    ):
        raise ValueError("Substituted release requirements")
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
    artifacts = set()
    runs = set()
    passed = {k: 0 for k in expected}
    original_windows = False
    for raw in trials:
        t = Trial.model_validate(raw)
        if t.scope != m.scope or not t.run or (t.workflow, t.run) in runs or t.workflow not in expected:
            raise ValueError("Duplicate or foreign run")
        required_input = {"load": "all", "windows": "extended-compare"}.get(t.workflow, "default")
        if t.effective_input != required_input:
            raise ValueError("Incomplete workflow inputs")
        if t.artifact in artifacts:
            raise ValueError("Reused trial evidence")
        artifacts.add(t.artifact)
        runs.add((t.workflow, t.run))
        jobs = expected[t.workflow]
        if t.caller is not None:
            if t.workflow != "windows" or t.caller != ".github/workflows/windows-repeat.yml":
                raise ValueError("Unexpected repeat caller")
            jobs = tuple(f"repeat / {name}" for name in jobs)
        elif t.workflow == "windows":
            original_windows = True
        if not t.passed or t.skipped or t.missing or t.failed or sorted(t.passed) != sorted(jobs):
            raise ValueError("Incomplete job evidence")
        passed[t.workflow] += 1
    if not original_windows:
        raise ValueError("Missing original Windows verification")
    if any(n < (3 if k in ("windows", "performance") else 1) for k, n in passed.items()):
        raise ValueError("Insufficient trials")
    return "DISABLED_ONLY"
