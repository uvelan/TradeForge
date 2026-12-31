"""Disposable evaluator for sealed, paired venue sessions. No fitting or policy activation."""

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from random import Random
from threading import RLock
from typing import cast

from .lineage import Artifact, Lineage
from .records import Branch, Session, Trial

__all__ = ["Artifact", "Branch", "GATES", "Lineage", "Registry", "Session", "Trial", "Verdict"]

GATES = tuple(f"R{n:02}" for n in range(1, 9))


@dataclass(frozen=True)
class Bound:
    metric: str
    mean: float
    lower: float


@dataclass(frozen=True)
class Day:
    day: str
    exclusion: str | None
    candidate_cents: int | None
    trades: int


@dataclass(frozen=True)
class Verdict:
    """worst_drawdown_cents is a conservative upper bound, unavailable for an incomplete candidate path."""

    registration: str
    evidence: str
    sessions: int
    trades: int
    research_met: bool
    eligible: bool
    reasons: tuple[str, ...]
    days: tuple[Day, ...]
    bounds: tuple[Bound, ...]
    mean_session_r: float | None
    worst_drawdown_cents: int | None
    worst_loss_cents: int


def _digest(value: object) -> str:
    data = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    return sha256(data).hexdigest()


def _bounds(trial: Trial, sessions: list[Session]) -> tuple[Bound, ...]:
    """Use identical session draws for every contrast. One-sided Bonferroni percentile bounds."""
    if not sessions:
        return ()
    metrics = ["gap", "incumbent", "flat"]
    if trial.objective == "exposure":
        metrics.append("hold_reduction")
    rows = []
    for day in sessions:
        vector = [cast(int, day.candidate.net_cents) - cast(int, control.net_cents)
                  for control in (day.gap, day.incumbent, day.flat)]
        if trial.objective == "exposure":
            vector.append(cast(int, day.gap.peak_holds) - cast(int, day.candidate.peak_holds))
        rows.append(vector)
    count = len(rows)
    draws: list[list[int]] = [[] for _ in metrics]
    rng = Random(trial.seed)
    for _ in range(trial.samples):
        sample = [rows[rng.randrange(count)] for _ in range(count)]
        for values, column in zip(draws, zip(*sample, strict=True), strict=True):
            values.append(sum(column))
    rank = trial.samples * (10_000-trial.confidence_bps) // (10_000 * len(metrics) * trial.family_size)
    if rank < 1:
        return ()
    return tuple(Bound(name, sum(row[j] for row in rows)/count, sorted(draws[j])[rank-1]/count)
                 for j, name in enumerate(metrics))


def _drawdown_bound(path: Iterable[Branch | None]) -> int | None:
    """Conservative peak-to-trough bound when the within-session ordering is unavailable.

    A session's trough can be D below its opening balance, and its peak can be
    D above its closing balance. Carry the largest possible prior peak relative
    to the next opening. Never bridge a gap or accept an impossible reported D.
    """
    carry = worst = 0
    for branch in path:
        if not isinstance(branch, Branch) or not branch.known:
            return None
        cash, decline = branch.net_cents, branch.drawdown_cents
        if cash is None or decline is None or decline < -cash:
            return None
        worst = max(worst, carry + decline)
        carry = max(decline, carry - cash)
    return worst


def _evaluate(trial: Trial, rows: tuple[Session, ...], passed: tuple[str, ...]) -> Verdict:
    by_day = {s.day: s for s in rows}
    if len(rows) != len(by_day) or by_day.keys() - set(trial.calendar):
        raise ValueError("duplicate or unscheduled session")
    days = []
    clean = []
    reasons = []
    trades = balance = worst_loss = 0
    for day in trial.calendar:
        row = by_day.get(day)
        reason = row.exclusion(trial) if row else "MISSING_SESSION"
        candidate = row.candidate if row else None
        cash = candidate.net_cents if isinstance(candidate, Branch) and candidate.known else None
        count = len(set(candidate.settled)) if isinstance(candidate, Branch) and candidate.known else 0
        days.append(Day(day, reason, cash, count))
        if reason and reason != "INTERRUPTED":
            reasons.append(reason)
        if cash is not None:
            worst_loss = max(worst_loss, -cash)
        if row and not reason and cash is not None:
            clean.append(row)
            trades += count
            balance += cash
    # Never let a break in a paired control or an interrupted loss disappear from risk evidence.
    full = [by_day.get(day) for day in trial.calendar]
    economic = _drawdown_bound(r.candidate if r else None for r in full)
    clean_bound = _drawdown_bound(r.candidate for r in clean)
    drawdown = max(economic, clean_bound) if economic is not None and clean_bound is not None else None
    if drawdown is None or any(_drawdown_bound(getattr(r, name, None) for r in full) is None
                               for name in ("gap", "incumbent", "flat")):
        reasons.append("UNVERIFIED_DRAWDOWN")
    if len(clean) < 30:
        reasons.append("SESSION_COUNT")
    if trades < 100:
        reasons.append("TRADE_COUNT")
    if (drawdown is not None and drawdown > trial.drawdown_limit_cents) or worst_loss > trial.tail_loss_cents:
        reasons.append("RISK_LIMIT")
    bounds = _bounds(trial, clean)
    if not bounds:
        reasons.append("INSUFFICIENT_RESAMPLES")
    if trial.objective == "exposure":
        if trial.min_reduction is None or trial.max_sacrifice_cents is None:
            reasons.append("DESCRIPTIVE_ONLY")
        elif bounds and (bounds[3].lower < trial.min_reduction or -bounds[0].lower > trial.max_sacrifice_cents):
            # The upper bound on sacrifice is the negative lower bound on net improvement.
            reasons.append("EXPOSURE_OBJECTIVE")
    elif bounds and bounds[0].lower <= 0:
        reasons.append("RETURN_OBJECTIVE")
    research = not reasons
    if any(b.lower <= 0 for b in bounds[:3]):
        reasons.append("NONPOSITIVE_LOWER_BOUND")
    if type(passed) is not tuple or len(passed) != len(GATES) or set(passed) != set(GATES):
        reasons.append("RELEASE_GATES")
    evidence = _digest([asdict(by_day[day]) for day in trial.calendar if day in by_day])
    return Verdict(_digest(asdict(trial)), evidence, len(clean), trades, research, not reasons,
                   tuple(dict.fromkeys(reasons)), tuple(days), bounds,
                   balance/(len(clean)*trial.risk_unit_cents) if clean else None, drawdown, worst_loss)


class Registry:
    """Own one isolated evaluation run. Only registered verdicts leave this in-memory evaluator."""

    def __init__(self, lineage: Lineage | None = None):
        self.lineage = lineage or Lineage()
        self._trials: dict[str, Trial] = {}
        self._reserved: set[str] = set()
        self._consumed: set[str] = set()
        self._results: dict[str, Verdict] = {}
        self._lock = RLock()
        self._study_attempts: list[str] = []
        self._study_active: str | None = None

    def register(self, trial: Trial, *, sources: tuple[str, ...] = ()) -> str:
        with self._lock:
            if trial.trial_id in self._trials or self._reserved.intersection(trial.calendar):
                raise ValueError("trial identity or holdout already reserved")
            self.lineage.reserve_holdout(trial.source_manifest, sources)
            self._reserved.update(trial.calendar)
            self._trials[trial.trial_id] = trial
            return _digest(asdict(trial))

    def evaluate(self, trial_id: str, sessions: tuple[Session, ...], *,
                 passed_gates: tuple[str, ...] = ()) -> Verdict:
        with self._lock:
            trial = self._consume(trial_id)
            self._results[trial_id] = _evaluate(trial, sessions, passed_gates)
            return self.verdict(trial_id)

    def _consume(self, trial_id: str) -> Trial:
        """Burn the holdout before inspecting any dependent pairing evidence."""
        with self._lock:
            trial = self._trials.get(trial_id)
            if trial is None or trial_id in self._consumed:
                raise ValueError("unregistered or consumed holdout")
            self._consumed.add(trial_id)
            if not self.lineage.allowed((trial.source_manifest,), "evaluation"):
                raise ValueError("revoked holdout")
            return trial

    def verdict(self, trial_id: str) -> Verdict:
        """Query current validity before use. Corrections invalidate even a prior passing verdict."""
        with self._lock:
            result = self._results[trial_id]
            if not self.lineage.allowed((self._trials[trial_id].source_manifest,), "evaluation"):
                return replace(result, eligible=False, research_met=False, reasons=(*result.reasons, "REVOKED"))
            return result
