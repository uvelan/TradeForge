"""One-variable synthetic studies. No dataset loader or qualification authority."""

from dataclasses import asdict, dataclass

from . import Registry, Session, Trial, _digest, _evaluate


@dataclass(frozen=True)
class Design:
    trial: Trial
    rights: str
    sources: tuple[str, ...]
    regimes: tuple[str, ...]
    baseline: tuple[tuple[str, str], ...]
    variant: tuple[tuple[str, str], ...]
    effect_cents: int
    required_sessions: int
    tail_sessions: int
    feasibility: str
    rollback: str

    def change(self):
        ref, alt = dict(self.baseline), dict(self.variant)
        if (
            not self.rights.strip()
            or not self.feasibility.strip()
            or not self.rollback.strip()
            or not self.sources
            or not self.regimes
            or any(not x.strip() for x in (*self.regimes, *self.sources))
            or not all(
                type(n) is int and n > 0 for n in (self.effect_cents, self.required_sessions, self.tail_sessions)
            )
            or len(ref) != len(self.baseline)
            or len(alt) != len(self.variant)
            or ref.keys() != alt.keys()
            or not {
                "cohort",
                "clock",
                "fees",
                "timing",
                "risk",
                "size",
                "attempts",
                "threshold",
                "priority",
                "reference",
            }
            <= ref.keys()
            or not all(v.strip() for v in (*ref.values(), *alt.values()))
        ):
            raise ValueError("incomplete design")
        changes = {k for k in ref if ref[k] != alt[k]}
        if len(changes) != 1 or not changes <= {"cohort", "stop", "quiet_ms"}:
            raise ValueError("one variable required")
        variable = changes.pop()
        if variable == "quiet_ms" and (
            ref[variable] != "off"
            or alt[variable] != "5000"
            or self.trial.risk_unit_cents != 109
            or self.trial.drawdown_limit_cents > 218
            or self.trial.tail_loss_cents > 218
        ):
            raise ValueError("changed FX controls")
        if variable == "stop" and (ref[variable] != "off" or not alt[variable].isdigit() or int(alt[variable]) <= 0):
            raise ValueError("one predeclared stop required")
        return variable


@dataclass(frozen=True)
class Pair:
    parent: str
    issuer: str
    day: str
    regime: str
    baseline: int | None
    variant: int | None
    baseline_request: int | None
    variant_request: int | None
    unpriced_ms: int
    overrun: int
    unsafe: bool
    tail: bool
    blocked: bool
    premature: bool = False
    missed_gain: int = 0
    affordable: bool | None = None
    missed_deadline: bool = False
    protection_delay_ms: int = 0


def _matched_changes(trial, by_day, sessions, reasons):
    """Only a changed exit on the same settled opportunity can supply FX evidence."""
    seen = set()
    changes = 0
    for session in sessions:
        if session.day in seen or session.day not in by_day:
            raise ValueError("duplicate or unscheduled session")
        seen.add(session.day)
        group = by_day[session.day]
        settled = set(session.gap.settled)
        matched = (
            len(group) == session.assessed
            and settled == set(session.candidate.settled)
            and settled <= {r.parent for r in group if not r.blocked}
            and all(
                r.baseline == r.variant
                or (None not in (r.baseline_request, r.variant_request) and r.baseline_request != r.variant_request)
                for r in group
            )
        )
        for field, branch in (("baseline", session.gap), ("variant", session.candidate)):
            amounts = [getattr(r, field) for r in group]
            if (
                None in amounts
                or sum(amounts) != branch.net_cents
                or len(branch.settled) != len(set(branch.settled))
                or any(getattr(r, field) and r.parent not in settled for r in group)
            ):
                matched = False
        if not matched:
            reasons.append("UNMATCHED_PATH")
        elif session.exclusion(trial) is None:
            changes += sum(
                r.parent in settled
                and not r.unsafe
                and not r.protection_delay_ms
                and r.baseline_request != r.variant_request
                and None not in (r.baseline_request, r.variant_request)
                for r in group
            )
    return changes


class Study:
    """Reuse the existing FX registry. India stays descriptive and outside FX gates."""

    def __init__(self, registry: Registry):
        self.registry = registry
        self._lock = registry._lock
        self._active = None
        self._attempts = registry._study_attempts

    def register(self, design):
        with self._lock:
            if self.registry._study_active is not None:
                raise ValueError("challenger already active")
            change = design.change()
            t = design.trial
            if t.family_size < len(self._attempts) + 1:
                raise ValueError("unaccounted trials")
            if change == "quiet_ms":
                self.registry.register(t, sources=design.sources)
                # Burn public eligibility under the same registry lock, before any data is visible.
                self.registry._consume(t.trial_id)
            else:
                self.registry.lineage.reserve_holdout(t.source_manifest, design.sources)
            pin = _digest(asdict(design))
            self._attempts.append(pin)
            self.registry._study_active = pin
            self._active = design, pin
            return pin

    def evaluate(self, pin, rows: tuple[Pair, ...], sessions: tuple[Session, ...] = ()):
        with self._lock:
            if not self._active or self._active[1] != pin:
                raise ValueError("missing or consumed registration")
            design, _ = self._active
            self._active = None
            self.registry._study_active = None
            t = design.trial
            if not self.registry.lineage.allowed((t.source_manifest,), "evaluation"):
                raise ValueError("rights revoked")
            if _digest(asdict(design)) != pin:
                raise ValueError("registration changed")
            by_day = {day: [] for day in t.calendar}
            parents = set()
            reasons = []
            for r in rows:
                if (
                    r.parent in parents
                    or not r.parent
                    or not r.issuer
                    or r.day not in by_day
                    or not all(type(x) is bool for x in (r.blocked, r.unsafe, r.tail, r.premature, r.missed_deadline))
                    or not all(
                        type(x) is int and x >= 0
                        for x in (r.unpriced_ms, r.overrun, r.missed_gain, r.protection_delay_ms)
                    )
                    or any(
                        x is not None and (type(x) is not int or x < 0) for x in (r.baseline_request, r.variant_request)
                    )
                    or (r.affordable is not None and type(r.affordable) is not bool)
                    or any(
                        x is not None and type(x) is not int
                        for x in (r.baseline, r.variant, r.baseline_request, r.variant_request)
                    )
                ):
                    raise ValueError("invalid or copied opportunity")
                parents.add(r.parent)
                by_day[r.day].append(r)
                if r.unsafe or r.protection_delay_ms:
                    reasons.append("SAFETY")
                if r.variant is None or r.baseline is None:
                    reasons.append("UNRESOLVED")
            if any(not group for group in by_day.values()):
                reasons.append("MISSING_PAIRS")
            if len({r.day for r in rows}) < design.required_sessions:
                reasons.append("FEASIBILITY")
            if not set(design.regimes) <= {r.regime for r in rows}:
                reasons.append("REGIMES")
            if len({r.day for r in rows if r.tail}) < design.tail_sessions:
                reasons.append("TAIL_COVERAGE")
            verdict = None
            if design.change() == "quiet_ms":
                changes = _matched_changes(t, by_day, sessions, reasons)
                if not changes:
                    reasons.append("NO_INCREMENTAL_EVIDENCE")
                elif "UNMATCHED_PATH" not in reasons and "SAFETY" not in reasons:
                    verdict = _evaluate(t, sessions, ())
                    reasons.extend(verdict.reasons)
                    if not verdict.bounds or verdict.bounds[0].lower < design.effect_cents:
                        reasons.append("EFFECT")
            else:
                changes = sum(r.baseline_request != r.variant_request for r in rows)
                reasons.append("INDIA_DESCRIPTIVE_ONLY")
            paired = {r.parent: None if None in (r.variant, r.baseline) else r.variant - r.baseline for r in rows}
            return dict(
                status="HOLD",
                registration=pin,
                reasons=sorted(set(reasons)),
                opportunities=len(rows),
                reported_request_changes=changes,
                premature_exits=sum(r.premature for r in rows),
                missed_gain=sum(r.missed_gain for r in rows),
                missed_deadlines=sum(r.missed_deadline for r in rows),
                protection_delay_ms=sum(r.protection_delay_ms for r in rows),
                affordable_issuers=len({r.issuer for r in rows if r.affordable})
                if rows and all(r.affordable is not None for r in rows)
                else None,
                blocked=sum(r.blocked for r in rows),
                unpriced_ms=sum(r.unpriced_ms for r in rows),
                overrun=sum(r.overrun for r in rows),
                paired=paired,
                session_deltas={
                    d: sum(paired[r.parent] for r in group)
                    if group and all(paired[r.parent] is not None for r in group)
                    else None
                    for d, group in by_day.items()
                },
                issuer_sessions=len({(r.day, r.issuer) for r in rows}),
                evidence=dict(
                    sessions=verdict.sessions,
                    trades=verdict.trades,
                    bounds=[asdict(b) for b in verdict.bounds],
                    drawdown=verdict.worst_drawdown_cents,
                    worst_loss=verdict.worst_loss_cents,
                )
                if verdict
                else None,
            )


def quiet_request(samples):
    """One held listing. Successful contact and a new held tick are different facts."""
    last = previous = None
    for now, contact, stamp, protect in samples:
        if type(now) is not int or (previous is not None and now <= previous):
            raise ValueError("invalid observation order")
        previous = now
        if protect is not False:
            return "EXISTING_PROTECTION", now
        if contact is not True:
            return "CONTACT_LOSS", now
        if type(stamp) is not int or not 0 <= stamp <= now or last is not None and stamp < last:
            return "UNKNOWN", None
        if last != stamp:
            last = stamp
        if now - last >= 5000:
            return "QUIET", now
    return "UNCHANGED", None


def exit_bid(samples, due, *, stop=None):
    """Consume validated executable bids only. No interpolation through a gap."""
    requested = prior = last = None
    for observed, received, bid in samples:
        if not all(type(x) is int for x in (observed, received, bid)) or not 0 <= observed <= received or bid <= 0:
            raise ValueError("unverified bid")
        if prior is not None and received < prior:
            raise ValueError("receipt reversal")
        if last is not None and (observed < last[0] or observed == last[0] and bid != last[1]):
            raise ValueError("bid order conflict")
        last = (observed, bid)
        prior = received
        if received - observed > 10000:
            continue
        if requested is not None:
            if observed > requested:
                return requested, observed, bid
        elif observed >= due:
            return due, observed, bid
        elif received < due and stop is not None and bid <= stop:
            requested = received
    return requested if requested is not None else due, None, None
