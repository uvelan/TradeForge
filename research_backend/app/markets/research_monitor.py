"""Deterministic offline diagnostics. No live activation, scheduling or trade authority."""

from collections import Counter, deque
from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from .contracts import Input, check, digest


class Policy(Input, frozen=True):
    window: int = Field(default=20, ge=2, le=1000)
    persistence: int = Field(default=3, ge=1, le=1000)
    cooldown: int = Field(default=20, ge=0, le=10_000)
    decline_paise: int = Field(default=100, gt=0)


class Observation(Input):
    id: str = Field(min_length=1, max_length=128)
    kind: Literal["PRICED", "RULE_REJECTION", "OPERATIONAL_MISS", "UNPRICED", "FILL_FAILURE"]
    net_paise: int | None = None

    @model_validator(mode="after")
    def outcome(self):
        if (self.net_paise is not None) != (self.kind == "PRICED"):
            raise ValueError("Only priced observations carry a net amount")
        return self


def _rows(observations):
    check(len(observations) <= 10_000, "Too many observations")
    rows = [Observation.model_validate(o) for o in observations]
    check(len(rows) == len({r.id for r in rows}), "Duplicate opportunity")
    return rows


def monitor(observations, policy=Policy()):
    """Freeze the first window as baseline. All clocks count priced observations.
    Cooldown excludes the next N samples and persistence restarts after cooldown.
    """
    rows = _rows(observations)
    counts = Counter(r.kind for r in rows)
    profile = policy.model_dump()
    baseline = running = priced = streak = quiet_until = 0
    recent = deque()
    alerts = []
    for row in rows:
        if row.net_paise is None:
            continue
        priced += 1
        if priced <= policy.window:
            baseline += row.net_paise
            continue
        recent.append(row.net_paise)
        running += row.net_paise
        if len(recent) > policy.window:
            running -= recent.popleft()
        if len(recent) < policy.window or priced <= quiet_until:
            continue
        breached = baseline - running >= policy.decline_paise * policy.window
        streak = streak + 1 if breached else 0
        if streak == policy.persistence:
            alerts.append(dict(id=row.id, priced=priced, baseline_sum_paise=baseline,
                               recent_sum_paise=running))
            quiet_until = priced + policy.cooldown
            streak = 0
    status = "ALERT" if alerts else "INSUFFICIENT" if priced < 2 * policy.window else "MONITORING"
    return dict(status=status, counts=dict(counts), priced=priced, alerts=alerts,
                pause_requested=bool(alerts), policy=profile, policy_id=digest(profile),
                evidence_id=digest([profile, [r.model_dump() for r in rows]]), order_authority=False)


def compare(alternatives, *, budget: int):
    """Replay the same ordered opportunity IDs, charging a slot for every attempt.

    A rule rejection spends no slot. A failed, missed or unpriced attempt consumes
    one and leaves total net unknown. The budget never depends on a future result.
    """
    check(2 <= len(alternatives) <= 12 and type(budget) is int and 1 <= budget <= 10_000,
          "Supply a common attempt budget and two to twelve alternatives")
    reference = None
    results = {}
    for name in sorted(alternatives):
        rows = _rows(alternatives[name])
        ids = [r.id for r in rows]
        check(reference is None or ids == reference, "Mismatched opportunity panel")
        reference = ids
        selected = [r for r in rows if r.kind != "RULE_REJECTION"][:budget]
        priced = [r.net_paise for r in selected if r.net_paise is not None]
        results[name] = dict(selected=[r.id for r in selected], priced=len(priced),
                             net_paise=sum(priced) if selected and len(priced) == len(selected) else None)
    return dict(budget=budget, alternatives=results, order_authority=False)


def review(report, *, reviewer: str, action: Literal["PAUSE", "RESUME", "REVERSE"],
           session: date, next_session: date, previous=None):
    """Record an advisory decision for the supplied next session. No position changes."""
    check(bool(reviewer.strip()) and session < next_session, "Reviewer and later session required")
    check(action in ("PAUSE", "RESUME", "REVERSE"), "Unknown review action")
    if previous:
        body = {k: v for k, v in previous.items() if k != "id"}
        check(digest(body) == previous["id"] and previous["effective"] <= session.isoformat(),
              "Invalid or pending previous decision")
    paused = previous["paused"] if previous else False
    if action == "REVERSE":
        check(previous is not None, "No previous decision to reverse")
        target = previous["was_paused"]
    else:
        target = action == "PAUSE"
    check(target != paused, "Review must change the advisory state")
    record = dict(action=action, reviewer=reviewer.strip(), session=session.isoformat(),
                  effective=next_session.isoformat(), previous=previous["id"] if previous else None,
                  was_paused=paused, paused=target, evidence_id=report["evidence_id"],
                  policy_id=report["policy_id"], active_positions_unchanged=True,
                  movement_filter_unchanged=True, order_authority=False)
    return dict(record, id=digest(record))
