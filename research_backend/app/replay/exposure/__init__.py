"""Additional synthetic FX vetoes. Create one Guard for each isolated portfolio run."""
from dataclasses import dataclass, field
from typing import Literal

from ..clock import Decision
from ..portfolio import Check

type Study = Literal["hold_only", "full"]


@dataclass(frozen=True)
class Revision:
    decision_id: int
    prior_id: int | None
    branch: str
    version: str
    view: Check
    gross_bps: int | None
    reasons: tuple[str, ...]
    decision: Decision

    @property
    def holds(self) -> int:
        # An overlapping ID still consumes both native obligations.
        return len(self.view.pending) + len(self.view.opened)


def _gross(view: Check) -> int | None:
    risk, capital = view.held_cents, view.capital_cents
    if type(risk) is not int or risk < 0 or type(capital) is not int or capital <= 0:
        return None
    return (risk * 10_000 + capital - 1) // capital


def _vetoes(view: Check, study: Study, gross: int | None) -> tuple[str, ...]:
    reasons = []
    if view.native_reason:
        reasons.append(view.native_reason)
    if gross is None:
        reasons.append("UNKNOWN_HEADROOM")
    if set(view.pending).intersection(view.opened):
        reasons.append("PARTIAL_UNSUPPORTED")
    if view.stage == "fill":
        if view.parent not in view.pending:
            reasons.append("MISSING_HOLD")
    elif view.parent in view.pending or view.parent in view.opened:
        reasons.append("DUPLICATE_HOLD")
    # Preserve the composite policy's priority and also expose all its binding conditions.
    if study == "full" and view.unavailable:
        reasons.append("RISK_UNPRICED")
    count = len(view.pending) + len(view.opened)
    if count + int(view.stage != "fill") > 2:
        reasons.append("RISK_MAX_HOLDS")
    if study == "full":
        if gross is not None and gross >= 150:
            reasons.append("RISK_GROSS_LIMIT")
        if view.spread > 25:
            reasons.append("RISK_COST_HIGH")
    return tuple(reasons)


def _ledger(view: Check) -> tuple:
    return view.pending, view.opened, view.unavailable, view.held_cents, view.capital_cents


@dataclass(frozen=True)
class Guard:
    """Portfolio overlay. Proposal approval is advisory until rechecked against the branch ledger."""
    study: Study
    branch: str
    _history: list[Revision] = field(default_factory=list, init=False, repr=False)
    _latest: dict[str, Revision] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self):
        if self.study not in ("hold_only", "full") or not self.branch:
            raise ValueError("invalid exposure binding")

    @property
    def history(self) -> tuple[Revision, ...]:
        return tuple(self._history)

    def _validate(self, view: Check, previous: Revision | None):
        if (view.stage not in ("proposal", "recheck", "reservation", "fill")
                or view.tick.seq is None or type(view.revision) is not int or view.revision < 0
                or type(view.spread) is not int or view.spread < 0 or not view.parent):
            raise ValueError("invalid exposure check")
        for ids in (view.pending, view.opened, view.unavailable):
            if not isinstance(ids, tuple) or len(set(ids)) != len(ids):
                raise ValueError("invalid exposure inventory")
        if self._history:
            last = self._history[-1]
            old = last.view
            if old.tick.visible(view.tick) is not True or old.revision > view.revision:
                raise ValueError("stale exposure check")
            if old.capital_cents != view.capital_cents:
                raise ValueError("branch capital changed")
            if old.revision == view.revision:
                committed = last.decision.status == "PROVEN" and old.stage in ("reservation", "fill")
                if committed or _ledger(old) != _ledger(view):
                    raise ValueError("stale ledger revision")
        if view.stage == "proposal":
            return
        prior_stage = {"recheck": "proposal", "reservation": "recheck", "fill": "reservation"}[view.stage]
        if previous is None or previous.view.stage != prior_stage or previous.decision.status != "PROVEN":
            raise ValueError("missing prior approval")
        prior = previous.view
        if view.stage == "fill":
            if prior.revision >= view.revision:
                raise ValueError("uncommitted reservation")
        elif view.tick != prior.tick or view.spread != prior.spread:
            raise ValueError("changed proposal inputs")
        elif view.stage == "reservation" and prior.revision != view.revision:
            raise ValueError("reservation requires a fresh recheck")

    def __call__(self, view: Check) -> Decision:
        previous = self._latest.get(view.parent)
        self._validate(view, previous)
        gross = _gross(view)
        reasons = _vetoes(view, self.study, gross)
        decision = Decision("DENIED", reasons[0]) if reasons else Decision("PROVEN", "RISK_PASS")
        revision = Revision(len(self._history)+1, previous.decision_id if previous else None,
                            self.branch, f"FX_EXPOSURE_V1/{self.study}", view, gross, reasons, decision)
        self._history.append(revision)
        self._latest[view.parent] = revision
        return decision
