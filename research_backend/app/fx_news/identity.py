"""Dated FX vintages, in explicitly identified native integer units."""

from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from ..contracts_v2 import ID, Record, Snapshot, Stamp
from ..forex_workspace import currencies
from ..market import FX_CURRENCIES


class Source(Record):
    id: ID
    currency: ID
    channel: Literal["calendar", "official", "consensus", "wire"]
    zone: str
    holidays: tuple[date, ...]
    from_ms: Stamp
    until_ms: Stamp

    @model_validator(mode="after")
    def validate_source(self):
        if self.currency not in FX_CURRENCIES or self.from_ms >= self.until_ms:
            raise ValueError("Invalid FX registration")
        ZoneInfo(self.zone)
        return self

    def scheduled_ms(self, local: datetime):
        if local.tzinfo is not None or local.microsecond or local.date() in self.holidays:
            raise ValueError("Unverified local release date")
        zone = ZoneInfo(self.zone)
        instants = {int(local.replace(tzinfo=zone, fold=f).timestamp()) for f in (0, 1)}
        if len(instants) != 1 or datetime.fromtimestamp(min(instants), zone).replace(tzinfo=None) != local:
            raise ValueError("Ambiguous or nonexistent time")
        return min(instants) * 1000


class Event(Record):
    currency: ID
    series: ID
    period: ID
    unit: ID


class Fact(Record):
    source: ID
    item: ID
    version: ID
    previous: ID | None
    status: Literal["original", "amended", "retracted", "reinstated"]
    event: Event
    kind: Literal["schedule", "forecast", "actual", "previous", "revised_previous", "wire"]
    value: int | None
    citation: ID
    published_ms: Stamp
    received_ms: Stamp
    processed_ms: Stamp
    mapped_ms: Stamp
    embargo_ms: Stamp
    committed_by_ms: Stamp
    precision_ms: Stamp = Field(ge=1)
    uncertainty_ms: Stamp
    clock_domain: Literal["UTC"]
    receipt_position: Stamp
    processing_position: Stamp
    committed: Stamp

    @model_validator(mode="after")
    def causal(self):
        if (self.previous is None) != (self.status == "original") or self.previous == self.version:
            raise ValueError("Invalid predecessor")
        if not (
            0 < self.receipt_position <= self.processing_position <= self.committed
            and self.received_ms <= self.processed_ms <= self.committed_by_ms
            and self.mapped_ms <= self.committed_by_ms
        ):
            raise ValueError("Missing commit proof")
        if (self.value is None) != (self.status == "retracted" or self.kind == "wire"):
            raise ValueError("Missing or unexpected value")
        if self.kind == "schedule" and self.value is not None and self.value < 0:
            raise ValueError("Invalid schedule")
        return self

    @property
    def latest_ms(self):
        return (
            max(self.published_ms, self.committed_by_ms, self.embargo_ms) + self.precision_ms - 1 + self.uncertainty_ms
        )

    def eligible(self, snapshot: Snapshot):
        return self.committed <= snapshot.position and self.latest_ms <= snapshot.scope.cutoff_ms

    def content(self):
        return self.model_dump(
            exclude={
                "received_ms",
                "processed_ms",
                "mapped_ms",
                "committed_by_ms",
                "receipt_position",
                "processing_position",
                "committed",
            }
        )


def validate(source: Source, fact: Fact):
    channel = {"schedule": "calendar", "forecast": "consensus", "wire": "wire"}.get(fact.kind, "official")
    if (
        source.id != fact.source
        or source.currency != fact.event.currency
        or source.channel != channel
        or not source.from_ms <= fact.received_ms < source.until_ms
    ):
        raise ValueError("Unregistered source, currency or role")


class History(Record):
    state: Literal["known", "conflict", "withdrawn"]
    chain: tuple[Fact, ...] = ()


def history(rows: tuple[Fact, ...], snapshot: Snapshot) -> History:
    """One source item only. A verified withdrawal survives late arrivals."""
    snapshot = Snapshot.model_validate(snapshot)
    if snapshot.scope.venue != "FX":
        raise ValueError("FX snapshot required")
    legs = currencies(snapshot.scope.subject)
    versions = {}
    conflict = History(state="conflict")
    for row in sorted((Fact.model_validate(f) for f in rows), key=lambda f: f.committed):
        if not row.eligible(snapshot):
            continue
        if row.event.currency not in legs:
            raise ValueError("Wrong currency scope")
        if versions.setdefault(row.version, row).content() != row.content():
            return conflict
    if not versions or len({(f.source, f.item, f.kind, f.event) for f in versions.values()}) != 1:
        return conflict
    tips = versions.keys() - {f.previous for f in versions.values()}
    withdrawn = History(state="withdrawn")
    blocked = withdrawn if any(f.status == "retracted" for f in versions.values()) else conflict
    if len(tips) != 1:
        return blocked
    chain = []
    item = versions[tips.pop()]
    for _ in versions:
        chain.append(item)
        if item.previous is None:
            break
        if item.previous not in versions:
            return blocked
        item = versions[item.previous]
    if len(chain) != len(versions) or item.previous is not None:
        return blocked
    chain.reverse()
    retired = False
    for item in chain:
        if item.status == "retracted":
            retired = True
        elif item.status == "reinstated" and retired:
            retired = False
        elif item.status == "reinstated" or retired:
            return blocked
    start = max((i for i, f in enumerate(chain) if f.status == "reinstated"), default=0)
    return withdrawn if retired else History(state="known", chain=tuple(chain[start:]))


def surprise(forecast: History, actual: History) -> int | None:
    if forecast.state != "known" or actual.state != "known" or not forecast.chain or not actual.chain:
        return None
    first = actual.chain[0]
    if first.kind != "actual" or any(f.kind != "forecast" or f.event != first.event for f in forecast.chain):
        return None
    eligible = None
    for vintage in forecast.chain:
        if vintage.latest_ms >= first.published_ms - first.uncertainty_ms or vintage.committed >= first.committed:
            break
        eligible = vintage.value
    return first.value - eligible if eligible is not None and first.value is not None else None
