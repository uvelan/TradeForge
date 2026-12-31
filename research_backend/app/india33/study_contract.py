"""India 3.3 offline research contracts. All timestamps are UTC milliseconds.

A family reserves inclusive calendar intervals on one synthetic feed. No
development sample, including a renamed vintage, is eligible for the seal.
Only the rehearsal coordinator invokes the pinned job. Review identities are
fixture roles and are never credentials for an external service.
"""

import hashlib
import json
from dataclasses import asdict, dataclass

DEFAULT_GRAPH = "b8617e0fd2ea93c14be35d2ab8b7212a9966d4381a0f73c35711b4ccb4d20fe6"
PAIRED_GRAPH = "5a6739c0a5d12ab55f19ca3e8274d7c9dbbd9040bc332197bd3cdcadda2889bd"
GRAPHS = {
    DEFAULT_GRAPH: (("swing",), ("intraday",), ("ownership",)),
    PAIRED_GRAPH: (("swing", "intraday"), ("ownership",)),
    "4d7c0c402cc78cbae6ae1cc1f445bbe4e6b12f05bf902aa62b6af2f29922a423": (("swing", "ownership"), ("intraday",)),
    "2e38fee5c733f7f57851a43bea2082c0810d7a7c4260c8f368f8651a18e38769": (("intraday", "ownership"), ("swing",)),
    "ed6ea04b5cc3c6d6010058e34e2927b463675c06aae3c33caf2961ddb0be18aa": (("swing", "intraday", "ownership"),),
}
RULES = {
    "intraday": ("session", "time-only", 1, 60),
    "swing": ("20-session block", "SMA", 10, 30),
    "ownership": ("year", "broad INR total return", 50, 10),
}


def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"), default=asdict)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@dataclass(frozen=True)
class Plan:
    horizon: str
    objective: str
    block: int
    dependence: int
    seed: int
    endpoints: int
    simulations: int
    tail_gain_bp: float

    @property
    def minimum(self):
        return max(100, 10 * self.block, RULES[self.horizon][3])

    @property
    def draws(self):
        return max(10_000, 2000 * self.endpoints)


@dataclass(frozen=True)
class Opportunity:
    issuer: str
    decision_ms: int
    setup: str
    routes: tuple[tuple[str, str], ...]  # venue, permanent listing
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class Feasibility:
    training_digest: str
    complete_units: int
    # Blinded total and conservative training estimate of priced count per block.
    coverage: tuple[tuple[int, int], ...]
    joint_successes: int
    plan_digest: str


@dataclass(frozen=True)
class Panel:
    plan: Plan
    author: str
    candidate_digest: str
    # Candidate digest commits build, schemas, eligibility, costs, policy and calendars.
    arms: tuple[str, ...]  # comparator, challenger(s), no-action
    discarded: tuple[str, ...]
    parents: tuple[Opportunity, ...]
    partitions: tuple[tuple[int, str], ...]
    feasibility: Feasibility
    # Inclusive primary units from the frozen trading calendar.
    units: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Family:
    trial: str
    feed: str
    vintage: str
    graph: str
    job_digest: str
    protocol_digest: str  # builder, sources, folds, embargo, hypotheses and missing rules
    start_ms: int
    end_ms: int
    maturity_ms: int
    expiry_ms: int
    panels: tuple[Panel, ...]


@dataclass(frozen=True)
class Review:
    family_digest: str
    horizon: str
    candidate_digest: str
    reviewer: str
    role: str
    verdict: str
    evidence_digest: str
    signed_ms: int
    output_digest: str = ""
    exclusions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Outcome:
    status: str
    gross_bp: float | None = None
    fees_bp: float = 0.0
    lower_bp: float | None = None
    upper_bp: float | None = None
    evidence_digest: str = ""
    exit_ms: int | None = None
    available_ms: int | None = None


@dataclass(frozen=True)
class Checks:
    # Reconciled portfolio ledger and independent evidence checks.
    complete: bool
    breach: bool
    cost_breach: bool
    exposure_breach: bool
    independent_blocks: tuple[int, int]
    regimes: int
    fees_bp: float
    turnover: float
    exposure: float
