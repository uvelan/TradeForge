"""Session goals for the paper driver. No clock reads, storage, orders or fill math.

The driver owns serialization, trading hours and ledger reconciliation. Only an
accepted reservation starts an attempt. Only a CLOSED ledger result supplies net.
Counters are plain JSON keyed by instrument identity. Keep unresolved holds across
boundaries and discard settled past sessions on the next eligible reservation.
"""
from datetime import datetime, timedelta
import re
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from .markets.contracts import Input, IST
from .paper_budget import Amount, Blocked, Key, require

NY = ZoneInfo("America/New_York")
Count = Annotated[int, Field(ge=1, le=100)]
Delay = Annotated[int, Field(ge=0, le=86_400_000)]


class Override(Input):
    win_target: Count | None = None
    max_attempts: Count | None = None
    retry_ms: Delay | None = None
    loss_limit: Amount | None = None


class Policy(Input):
    win_target: Count = 1
    max_attempts: Count = 3
    retry_ms: Delay = 60_000
    issuer_lock: bool = True
    loss_limit: Amount | None = None
    overrides: dict[Key, Override] = Field(default_factory=dict, max_length=4)

    def limits(self, identity):
        values = dict(win_target=self.win_target, max_attempts=self.max_attempts,
                      retry_ms=self.retry_ms, loss_limit=self.loss_limit)
        if identity in self.overrides:
            values.update(self.overrides[identity].model_dump(exclude_none=True))
        return values

    @model_validator(mode="after")
    def achievable(self):
        for identity in (None, *self.overrides):
            values = self.limits(identity)
            if values["win_target"] > values["max_attempts"]:
                raise ValueError("Win target exceeds the allowed attempts")
        return self


def session_id(item, at_ms):
    """Label by FX opening date in New York or the Indian venue's local date."""
    require(type(at_ms) is int and 0 <= at_ms < 253402214400000, "INVALID_CLOCK")
    venue = item["venue"]
    require(venue in ("FX", "NSE", "BSE"), "UNKNOWN_VENUE")
    local = datetime.fromtimestamp(at_ms // 1000, NY if venue == "FX" else IST)
    day = local.date()
    if venue == "FX":
        if local.hour < 17:
            day -= timedelta(days=1)
        # Friday and Saturday have no new opening. Keep the Thursday session
        # through the weekend until Sunday's 17:00 opening, even on DST changes.
        if day.weekday() in (4, 5):
            day -= timedelta(days=day.weekday() - 3)
    return f"{venue}:{day.isoformat()}"


def _issuer(item):
    return None if item["venue"] == "FX" else item.get("isin")


def _stats(rows):
    attempts = [entry for row in rows for entry in row["reservations"].values()]
    closed = [entry for entry in attempts if entry.get("net") is not None]
    return dict(attempts=len(attempts), wins=sum(e["net"] > 0 for e in closed),
                targets=sum(e["trigger"] == "TARGET" for e in closed),
                time_wins=sum(e["trigger"] == "TIME" and e["net"] > 0 for e in closed),
                net=sum(e["net"] for e in closed), active=any("finished_ms" not in e for e in attempts))


def _check(stats, limits, last, at):
    if stats["active"]:
        return "INSTRUMENT_BUSY", 0
    if stats["wins"] >= limits["win_target"]:
        return "WIN_TARGET_REACHED", 0
    if limits["loss_limit"] is not None and stats["net"] <= -limits["loss_limit"]:
        return "LOSS_LIMIT", 0
    if stats["attempts"] >= limits["max_attempts"]:
        return "ATTEMPT_LIMIT", 0
    if last is not None and at < last + limits["retry_ms"]:
        return "RETRY_COOLDOWN", last + limits["retry_ms"] - at
    return None, 0


def _issuer_check(rows, policy, limits, at):
    """An alternate listing cannot spend the same issuer's attempt budget twice."""
    totals = _stats(rows.values())
    if totals["active"]:
        return "INSTRUMENT_BUSY", 0
    combined = dict(limits)
    for identity, row in sorted(rows.items()):
        local = policy.limits(identity)
        cause, wait = _check(_stats([row]), local, row["last_ms"], at)
        if cause:
            return cause, wait
        for name in ("win_target", "max_attempts", "loss_limit"):
            if local[name] is not None:
                combined[name] = min(local[name], combined[name] or local[name])
        combined["retry_ms"] = max(combined["retry_ms"], local["retry_ms"])
    return _check(totals, combined, max(r["last_ms"] for r in rows.values()), at)


def summary(counters, policy, item, at):
    """Read-only projection. Net and any loss limit use USD cents or INR paise."""
    key, issuer = item["identity"], _issuer(item)
    current = session_id(item, at)
    limits = policy.limits(key)
    own = counters.get(key)
    if own:
        require(own["venue"] == item["venue"] and own["issuer"] == issuer, "MAPPING_CHANGED")
        if own["session_id"] != current and not _stats([own])["active"]:
            own = None
    stats = _stats([own] if own else [])
    if own and "attempt_base" in own:
        base = own["attempt_base"]
        require(item["venue"] == "FX" and type(base) is int and 0 <= base <= stats["attempts"],
                "INVALID_ATTEMPT_BASE")
        stats["attempts"] -= base
    cause, wait = _check(stats, limits, own["last_ms"] if own else None, at)
    issuer_reason = None
    if any(row["last_ms"] > at for row in counters.values()):
        cause, wait = "CLOCK_REVERSED", 0
    if not cause and policy.issuer_lock and item["venue"] != "FX":
        if not issuer:
            cause = "UNKNOWN_ISSUER"
        else:
            rows = {k: r for k, r in counters.items() if r["issuer"] == issuer and
                    (r["session_id"].split(":")[1] == current.split(":")[1] or _stats([r])["active"])}
            if rows.keys() - {key}:
                issuer_reason, wait = _issuer_check(rows, policy, limits, at)
                if issuer_reason:
                    cause = "ISSUER_LOCK"
    return dict(**stats, **limits, reason=cause, issuer_reason=issuer_reason, retry_after_ms=wait,
                session_id=own["session_id"] if own else current)


def reason(counters, policy, item, at):
    return summary(counters, policy, item, at)["reason"]


def reset_fx_attempts(counters, policy, item, at):
    """Explicit paper reset. Preserve settled reservations, goals, P&L and cooldown."""
    require(item["venue"] == "FX" and reason(counters, policy, item, at) == "ATTEMPT_LIMIT",
            "ATTEMPT_RESET_UNAVAILABLE")
    row = counters[item["identity"]]
    row["attempt_base"] = len(row["reservations"])


def reserve(counters, policy, item, at, reservation):
    """Apply a RESERVED result once. Never replace an unresolved earlier hold."""
    key = item["identity"]
    require(isinstance(reservation, str) and 0 < len(reservation) <= 96, "INVALID_RESERVATION")
    for identity, row in counters.items():
        if reservation in row["reservations"]:
            require(identity == key and row["issuer"] == _issuer(item) and row["venue"] == item["venue"],
                    "GOAL_CONFLICT")
            return False
    cause = reason(counters, policy, item, at)
    if cause:
        raise Blocked(cause)
    current = session_id(item, at)
    # Identity can leave the watchlist. Expire old settled rows by venue, never
    # by the set of symbols selected for this cycle or by a file rotation.
    for identity, row in list(counters.items()):
        if row["venue"] == item["venue"] and row["session_id"] != current and not _stats([row])["active"]:
            del counters[identity]
    row = counters.setdefault(key, dict(session_id=current, venue=item["venue"], issuer=_issuer(item),
                                        reservations={}))
    row["reservations"][reservation] = dict(started_ms=at)
    row["last_ms"] = at
    return True


def _finish(counters, item, at, reservation, net, trigger):
    row = counters.get(item["identity"])
    require(row and row["venue"] == item["venue"] and row["issuer"] == _issuer(item)
            and reservation in row["reservations"], "UNKNOWN_RESERVATION")
    entry = row["reservations"][reservation]
    if "finished_ms" in entry:
        require((entry["net"], entry["trigger"]) == (net, trigger), "GOAL_CONFLICT")
        return False
    require(type(at) is int and at >= row["last_ms"], "CLOCK_REVERSED")
    entry.update(finished_ms=at, net=net, trigger=trigger)
    row["last_ms"] = at
    return True


def cancel(counters, policy, item, at, reservation):
    """An expired or cancelled hold uses an attempt, never a win."""
    return _finish(counters, item, at, reservation, None, None)


def close(counters, policy, item, at, reservation, net, trigger):
    """Post the complete native episode result under the original reservation day."""
    require(type(net) is int, "INVALID_EPISODE_NET")
    require(isinstance(trigger, str) and re.fullmatch("[A-Z][A-Z0-9_]{0,63}", trigger)
            and trigger not in ("OPEN", "REDUCED", "PARTIAL", "CANCEL", "EXPIRE"), "INVALID_EXIT_TRIGGER")
    return _finish(counters, item, at, reservation, net, trigger)
