"""Frozen synthetic trial inputs. All cash values are integer cents after costs."""

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from ..attribution import Branch as AttributionBranch


def _natural(value: object) -> bool:
    return type(value) is int and value >= 0


@dataclass(frozen=True)
class Trial:
    trial_id: str
    candidate: str
    calendar: tuple[str, ...]
    source_manifest: str
    risk_unit_cents: int
    drawdown_limit_cents: int
    tail_loss_cents: int
    objective: Literal["return", "exposure"] = "return"
    min_reduction: int | float | None = None
    max_sacrifice_cents: int | None = None
    coverage_bps: int = 10_000
    confidence_bps: int = 9500
    family_size: int = 1
    samples: int = 2000
    seed: int = 0
    fit_through: str | None = None
    horizon_days: int = 1
    embargo_days: int = 1
    abandoned: tuple[str, ...] = ()
    protocol: str = "PAIRED_SESSION_BOOTSTRAP_BONFERRONI_V1"

    def __post_init__(self):
        if (not all(type(k) is str and k.strip() for k in (self.trial_id, self.candidate, self.source_manifest))
                or self.objective not in ("return", "exposure") or self.protocol != "PAIRED_SESSION_BOOTSTRAP_BONFERRONI_V1"
                or type(self.calendar) is not tuple or not self.calendar or tuple(sorted(set(self.calendar))) != self.calendar
                or any(date.fromisoformat(k).isoformat() != k for k in self.calendar)
                or type(self.abandoned) is not tuple or any(type(k) is not str or not k for k in self.abandoned)):
            raise ValueError("invalid trial or session calendar")
        counts = (self.risk_unit_cents, self.drawdown_limit_cents, self.tail_loss_cents, self.coverage_bps,
                  self.confidence_bps, self.family_size, self.samples, self.seed, self.horizon_days, self.embargo_days)
        if (not all(map(_natural, counts)) or not 0 < self.coverage_bps <= 10_000
                or not 5000 < self.confidence_bps < 10_000 or not self.risk_unit_cents
                or self.family_size <= len(self.abandoned) or self.samples < 1000
                or not self.horizon_days or not self.embargo_days):
            raise ValueError("invalid preregistered limits")
        if self.min_reduction is not None and (type(self.min_reduction) not in (int, float)
                                               or not 0 < self.min_reduction < float("inf")):
            raise ValueError("invalid exposure target")
        if self.max_sacrifice_cents is not None and not _natural(self.max_sacrifice_cents):
            raise ValueError("invalid sacrifice limit")
        if self.fit_through is not None:
            gap = date.fromisoformat(self.calendar[0]) - date.fromisoformat(self.fit_through)
            if gap.days <= self.horizon_days + self.embargo_days:
                raise ValueError("training interval overlaps holdout or embargo")


@dataclass(frozen=True)
class Branch:
    net_cents: int | None
    settled: tuple[str, ...]
    peak_holds: int | None
    drawdown_cents: int | None
    complete: bool = True
    interrupted: bool = False

    @property
    def known(self) -> bool:
        return (self.complete is True and type(self.net_cents) is int and type(self.settled) is tuple
                and all(type(k) is str and k.strip() for k in self.settled)
                and (bool(self.settled) or self.net_cents <= 0)
                and _natural(self.peak_holds) and _natural(self.drawdown_cents)
                and (not self.settled or bool(self.peak_holds))
                and type(self.interrupted) is bool)

    @classmethod
    def from_attribution(cls, branch: "AttributionBranch") -> "Branch":
        """Use full chronological results only. Native fees are already posted."""
        report = branch.report
        rows = report.results
        settled = tuple(row.parent for row in rows if row.status == "settled")
        costs = {review.parent: review.compute_cents for review in branch.reviews}
        parents = {r.parent for r in rows}
        known = (report.uncertainty is None and type(report.cash_cents) is int
                 and len(parents) == len(rows) and len(costs) == len(branch.reviews)
                 and costs.keys() == parents and all(map(_natural, costs.values()))
                 and all(r.basis == "simulated" and type(r.net_cents) is int
                         and (r.status == "settled" or (r.status == "no_trade" and r.net_cents == 0)) for r in rows))
        net = drawdown = None
        if known:
            charges = sum(c for c in costs.values() if c is not None)
            net = sum(r.net_cents for r in rows if r.net_cents is not None) - charges
            # Native drawdown excludes compute. Without charge times all debits could fall in the same decline.
            if _natural(report.drawdown_cents) and report.drawdown_cents is not None:
                drawdown = report.drawdown_cents + charges
        return cls(net, settled, report.peak_holds, drawdown, known,
                   report.interrupted or any(r.interrupted for r in rows))


@dataclass(frozen=True)
class Session:
    day: str
    expected: int
    assessed: int
    candidate: Branch
    gap: Branch
    incumbent: Branch
    flat: Branch
    interrupted: bool = False

    def exclusion(self, trial: Trial) -> str | None:
        if (not _natural(self.expected) or not _natural(self.assessed) or not 0 < self.expected
                or self.assessed > self.expected or self.assessed * 10_000 < self.expected * trial.coverage_bps):
            return "COVERAGE"
        branches = (self.candidate, self.gap, self.incumbent, self.flat)
        if (not all(isinstance(branch, Branch) and branch.known for branch in branches)
                or type(self.interrupted) is not bool):
            return "UNRESOLVED"
        if any((self.flat.net_cents, self.flat.settled, self.flat.peak_holds, self.flat.drawdown_cents)):
            return "INVALID_FLAT"
        if len({key for branch in branches for key in branch.settled}) > self.assessed:
            return "COVERAGE"
        if self.interrupted or any(b.interrupted for b in branches):
            return "INTERRUPTED"
        return None
