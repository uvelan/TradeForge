"""Offline schedule transcript. No scheduler, permission, transfer or publication API.

One journal observes both partitions in a rehearsal. Its external reader must
supply a consistent snapshot of the original schedule, control heads, lease
and domain result. In-memory evidence is never restart authority.
"""

from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from threading import Lock
from types import MappingProxyType
from typing import Annotated, Literal, NamedTuple
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Epoch = Annotated[int, Field(gt=0, lt=2**63)]
Stamp = Annotated[int, Field(ge=0, lt=253402214400000)]


class Rule(NamedTuple):
    owner: str
    partition: str
    phases: tuple[str, ...]
    checks: frozenset[str]


_ROUTINE = Rule(
    "India data lead",
    "INDIA",
    ("PREMARKET", "OPEN_REVIEW", "REVIEW"),
    frozenset({"venue_calendar", "no_external_refresh", "no_coaching"}),
)
RULES = MappingProxyType(
    {
        ("BACKUP", "LOCAL"): Rule("Storage lead", "LEGACY", ("VERIFY",), frozenset({"verified_destination"})),
        ("RETENTION", "FX"): Rule("FX data lead", "FX", ("ARCHIVE",), frozenset({"oldest_finished", "resolved"})),
        ("RECORD", "FX"): Rule("FX data lead", "INTERACTIVE", (), frozenset()),
        ("RECOVERY", "FX"): Rule("FX data lead", "INTERACTIVE", (), frozenset()),
        ("PAPER_START", "FX"): Rule("FX paper lead", "INTERACTIVE", (), frozenset()),
        ("ROUTINE", "NSE"): _ROUTINE,
        ("ROUTINE", "BSE"): _ROUTINE,
        ("MIDNIGHT", "FX"): Rule("FX research lead", "FX", ("SUMMARY",), frozenset({"quality_only", "external_clear"})),
    }
)


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid", revalidate_instances="always")


class Slot(Record):
    job: str
    venue: str
    session: Annotated[str, Field(min_length=1, max_length=128)]
    phase: str
    partition: str
    profile: UUID
    settings: Digest
    destination: Digest | None
    saved_ms: Stamp
    due_ms: Stamp
    end_ms: Stamp


class Lease(Record):
    slot: Slot
    generation: Epoch
    stop_revision: Epoch
    recovery_revision: Epoch
    rights_revision: Epoch
    token: UUID
    attempt: Annotated[int, Field(ge=1, le=3)]
    claimed_ms: Stamp
    until_ms: Stamp


class Snapshot(Record):
    lease: Lease
    checks: frozenset[str]
    stopped: bool
    quarantined: bool
    outcome: Literal["claimed", "published", "confirmed_no_effect"]
    proof: Digest | None


def _window(slot: Slot, now: int):
    if not slot.saved_ms <= slot.due_ms <= now < slot.end_ms:
        return False
    if slot.job == "BACKUP":
        return (
            slot.session == str(datetime.fromtimestamp(now // 1000, UTC).date())
            and slot.due_ms // 86400000 == now // 86400000
            and slot.end_ms == (now // 86400000 + 1) * 86400000
        )
    if slot.job == "ROUTINE":
        local = datetime.fromtimestamp(now // 1000, ZoneInfo("Asia/Kolkata"))
        midnight = datetime.combine(local.date() + timedelta(days=1), time(), local.tzinfo)
        return (
            slot.session == str(local.date())
            and slot.end_ms <= int(midnight.timestamp()) * 1000
            and slot.due_ms >= int(midnight.timestamp()) * 1000 - 86400000
        )
    if slot.job == "MIDNIGHT":
        zone = ZoneInfo("America/New_York")
        day = datetime.fromtimestamp(slot.due_ms // 1000, zone).date()
        following = day + timedelta(days=3 if day.weekday() == 4 else 1)
        return (
            day.weekday() < 5
            and slot.session == str(day)
            and slot.due_ms == int(datetime.combine(day, time(5, 5), zone).timestamp()) * 1000
            and slot.end_ms == int(datetime.combine(following, time(5, 5), zone).timestamp()) * 1000
        )
    return slot.session == slot.session.strip() and bool(slot.session)


class Journal:
    """Observe original claims and receipts. An unresolved claim cannot be retried."""

    def __init__(
        self,
        read: Callable[[str, str], Snapshot | None],
        clock_ms: Callable[[], int],
        incumbent: UUID,
        destination: Digest,
    ):
        self._read, self._clock = read, clock_ms
        self._backup = incumbent, destination
        self._lock = Lock()
        self._events: list[tuple[int, Snapshot]] = []
        self._active: dict[tuple[str, str], Lease] = {}
        self._last: dict[tuple[str, str, str, str], tuple[int, Snapshot]] = {}
        self._seen: set[UUID] = set()
        self._fenced: set[UUID] = set()
        self._heads: dict[tuple[str, str], tuple[int, ...]] = {}
        self._proofs: set[str] = set()
        self._halted: set[UUID] = set()

    @property
    def transcript(self):
        with self._lock:
            return tuple(self._events)

    def observe(self, candidate: Lease) -> None:
        lease = Lease.model_validate(candidate)
        slot = lease.slot
        identity = slot.job, slot.venue
        rule = RULES.get(identity)
        if not rule or slot.phase not in rule.phases or slot.partition != rule.partition:
            raise PermissionError("Unsupported schedule or owner")
        if slot.job == "BACKUP":
            if (slot.profile, slot.destination) != self._backup or slot.destination is None:
                raise PermissionError("Different backup owner or destination")
        elif slot.destination is not None:
            raise PermissionError("Unexpected destination")
        # Neither a changed profile, lease, destination nor generation creates another occurrence.
        key = (*identity, slot.session, slot.phase)
        with self._lock:
            active = self._active.get(identity)
            try:
                current = Snapshot.model_validate(self._read(*identity))
                authority = current.lease
                if (authority.slot.job, authority.slot.venue) != identity:
                    raise PermissionError("Wrong schedule snapshot")
            except Exception:
                if active:
                    self._fenced.add(active.token)
                raise PermissionError("Missing current evidence") from None
            if current.stopped or current.quarantined:
                self._halted.add(authority.slot.profile)
            revisions = (
                authority.generation,
                authority.stop_revision,
                authority.recovery_revision,
                authority.rights_revision,
            )
            previous_heads = self._heads.get(identity, revisions)
            regressed = any(new < old for new, old in zip(revisions, previous_heads, strict=True))
            expected = {"enabled", "reviewed", "owner_confirmed", "reconciled"} | rule.checks
            invalid = authority.slot.profile in self._halted or expected != current.checks or regressed
            if not regressed:
                self._heads[identity] = revisions
            now = self._clock()
            if active and (
                active != authority
                or invalid
                or type(now) is not int
                or now >= min(active.until_ms, active.slot.end_ms)
            ):
                # A stale parent cannot revive its original callback by returning to the former settings.
                self._fenced.add(active.token)
            if (
                invalid
                or authority != lease
                or lease.token in self._fenced
                or type(now) is not int
                or (self._events and now < self._events[-1][0])
                or not slot.due_ms <= lease.claimed_ms <= now < lease.until_ms <= lease.claimed_ms + 300000
                or not _window(slot, now)
            ):
                raise PermissionError("Stale or unverified callback")
            if current.outcome == "claimed":
                if current.proof is not None or identity in self._active or lease.token in self._seen:
                    raise PermissionError("Duplicate or outstanding claim")
                if key in self._last:
                    stamp, previous = self._last[key]
                    delay = 300000 if slot.job == "BACKUP" else 60000
                    if (
                        previous.outcome != "confirmed_no_effect"
                        or previous.lease.slot != slot
                        or lease.attempt != previous.lease.attempt + 1
                        or lease.claimed_ms < stamp + delay
                    ):
                        raise PermissionError("Unproved retry")
                elif lease.attempt != 1:
                    raise PermissionError("Missing earlier attempts")
                self._seen.add(lease.token)
                self._active[identity] = lease
            else:
                if current.proof is None or current.proof in self._proofs or active != lease:
                    raise PermissionError("No matching open occurrence")
                self._proofs.add(current.proof)
                del self._active[identity]
            self._events.append((now, current))
            self._last[key] = (now, current)
