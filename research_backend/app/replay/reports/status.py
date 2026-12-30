"""Immutable observations. Without a trusted surveillance record, current state is unknown."""
from dataclasses import asdict, dataclass, fields

from ..receipts._checks import check, clock


def _counts(record: object, skip: tuple[str, ...] = ()) -> None:
    for item in fields(record):  # type: ignore[arg-type]
        if item.name not in skip and (value := getattr(record, item.name)) is not None:
            clock(value)


def _flag(value: bool | None) -> None:
    check(value is None or type(value) is bool, "invalid status")


@dataclass(frozen=True)
class Pool:
    family: str
    open: int | None = None
    pending: int | None = None
    unpriced: int | None = None
    unsettled: int | None = None
    oldest_exit_ms: int | None = None
    owner: int | None = None
    last_mark_ms: int | None = None
    reduction: str = "unknown"
    remaining_ms: int | None = None
    risk_cents: int | None = None
    entry: str = "unknown"
    state: str = "unknown"

    def __post_init__(self):
        _counts(self, ("family", "reduction", "entry", "state"))
        check(self.family in ("Original", "V3") and self.reduction in ("unknown", "active", "expired", "revoked")
              and self.entry in ("unknown", "enabled", "blocked")
              and self.state in ("unknown", "protection_only", "reconciling", "stopped", "observing", "unpriced"),
              "invalid pool")
        if self.unpriced is not None:
            check(self.open is not None and self.unpriced <= self.open, "invalid unpriced inventory")
        if self.reduction == "active":
            check(self.remaining_ms and self.owner is not None, "missing reduction evidence")
        else:
            check(self.remaining_ms in (None, 0), "invalid authority duration")
        if self.state == "unpriced":
            check(self.unpriced, "missing inventory")


@dataclass(frozen=True)
class Health:
    service_age_ms: int | None = None
    provider_age_ms: int | None = None
    tick_age_ms: int | None = None
    observer_age_ms: int | None = None
    recorder_age_ms: int | None = None
    cursor: int | None = None
    generation: int | None = None
    peers: bool | None = None
    gaps: int | None = None
    projection_stale: bool | None = None
    last_verified_ms: int | None = None
    incident_ms: int | None = None

    def __post_init__(self):
        _counts(self, ("peers", "projection_stale"))
        _flag(self.peers)
        _flag(self.projection_stale)
        if self.projection_stale is False:
            check(None not in (self.cursor, self.generation, self.last_verified_ms), "missing projection evidence")


@dataclass(frozen=True)
class Research:
    sessions: int | None = None
    trades: int | None = None
    holdout: str = "unknown"
    queue_ms: int | None = None
    service_ms: int | None = None
    budget_micros: int | None = None
    verdict: str = "unknown"
    eligible: bool | None = None

    def __post_init__(self):
        _counts(self, ("holdout", "eligible", "verdict"))
        _flag(self.eligible)
        check(self.holdout in ("unknown", "sealed", "revoked")
              and self.verdict in ("unknown", "inconclusive", "met", "failed"), "invalid research status")
        if self.eligible:
            check(self.verdict == "met" and self.holdout == "sealed" and (self.sessions or 0) >= 30
                  and (self.trades or 0) >= 100, "unsupported eligibility")


@dataclass(frozen=True)
class Surveillance:
    as_of_ms: int | None = None
    pools: tuple[Pool, Pool] = (Pool("Original"), Pool("V3"))
    health: Health = Health()
    research: Research = Research()

    def export(self) -> dict:
        check(type(self.health) is Health and type(self.research) is Research and type(self.pools) is tuple
              and all(type(p) is Pool for p in self.pools)
              and tuple(p.family for p in self.pools) == ("Original", "V3"), "untrusted status")
        health = self.health
        if self.as_of_ms is not None:
            clock(self.as_of_ms)
        for stamp in (health.last_verified_ms, *(p.last_mark_ms for p in self.pools)):
            if stamp is not None:
                check(self.as_of_ms is not None and stamp <= self.as_of_ms, "future projection")
        for pool in self.pools:
            if pool.entry == "enabled":
                check(pool.state == "observing" and pool.reduction == "active" and self.as_of_ms is not None
                      and pool.unpriced == pool.unsettled == 0 and health.projection_stale is False and health.peers
                      and all(age is not None and age < 5000 for age in (
                          health.observer_age_ms, health.recorder_age_ms, health.tick_age_ms, health.service_age_ms,
                          health.provider_age_ms)), "unsafe entry state")
        return dict(as_of_ms=self.as_of_ms, pools=[asdict(p) for p in self.pools],
                    health=asdict(health), research=asdict(self.research))
