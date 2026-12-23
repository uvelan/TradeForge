"""Append-only preregistration. Reading outcomes consumes an entire holdout once."""
import json
from typing import Literal

from pydantic import Field, model_validator

from .. import db
from . import providers
from .company_evidence import Digest, Key
from .contracts import Input, canonical, check, digest

REGISTER = "TRIAL_REGISTER_V2"
SEALED = "TRIAL_SEALED_V2/"
RESULT = "TRIAL_RESULT_V2/"


class Opportunity(Input):
    symbol: str = Field(min_length=1, max_length=32)
    cutoff: int = Field(gt=0)
    end: int = Field(gt=0)


class Protocol(Input):
    name: Key
    feed: Key
    strategy: Digest
    panel: Digest
    baseline: Digest
    costs: Digest
    stop_rule: str = Field(min_length=1, max_length=256)
    thresholds: dict[Key, int] = Field(min_length=1, max_length=32)
    train_start: int
    train_end: int
    horizon_ms: int = Field(gt=0)
    embargo_ms: int = Field(ge=0)
    start: int
    end: int
    variants: list[Key] = Field(min_length=1, max_length=100)
    opportunities: list[Opportunity] = Field(min_length=1, max_length=10000)

    @model_validator(mode="after")
    def validate_panel(self):
        if not 0 < self.train_start < self.train_end <= self.start - self.embargo_ms < self.end - self.embargo_ms:
            raise ValueError("Training, embargo and holdout must be ordered")
        if len(set(self.variants)) != len(self.variants):
            raise ValueError("Duplicate variant")
        self.opportunities.sort(key=lambda x: (x.cutoff, x.symbol))
        ends = {}
        for item in self.opportunities:
            if (not self.start <= item.cutoff < item.end <= self.end
                    or item.end - item.cutoff != self.horizon_ms
                    or item.cutoff < ends.get(item.symbol, 0)):
                raise ValueError("Duplicate, overlapping or out-of-panel label")
            ends[item.symbol] = item.end
        if self.panel != digest([o.model_dump() for o in self.opportunities]):
            raise ValueError("Opportunity digest mismatch")
        return self


class Result(Input):
    status: Literal["MEASURED", "FAILED", "DISCARDED"]
    reason: str = Field(min_length=1, max_length=256)
    receipt: Digest | None = None

    @model_validator(mode="after")
    def evidence(self):
        if (self.status == "MEASURED") != bool(self.receipt):
            raise ValueError("Measured outcomes require an evidence receipt")
        return self


def _put(conn, kind, payload):
    key = digest([kind, payload])
    conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (key, kind, providers.now(), canonical(payload)))
    return key


def _get(conn, kind, key=None):
    row = conn.execute("SELECT id,payload FROM desk_report WHERE kind=?" + (" AND id=?" if key else ""),
                       (kind, key) if key else (kind,)).fetchone()
    if not row:
        return None
    data = json.loads(row["payload"])
    check(row["id"] == digest([kind, data]), "Trial receipt changed", 409)
    return data


def register(protocol: Protocol):
    body = protocol.model_dump()
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        # One period per feed, across all strategies. A family of variants shares a single freeze.
        scope = REGISTER + "/" + protocol.feed.upper()
        prior = conn.execute("SELECT id,payload FROM desk_report WHERE kind=? LIMIT 1001", (scope,)).fetchall()
        check(len(prior) < 1000, "Trial archive requires review", 409)
        for key, payload in prior:
            item = json.loads(payload)
            check(key == digest([scope, item]), "Prior registration changed", 409)
            check(protocol.start >= item["end"] or protocol.end <= item["start"],
                  "Period already reserved or examined", 409)
        if protocol.feed.upper() in ("EXNESS", "METAQUOTES"):
            check(protocol.start >= 1797552000000, "FX archive is discovery evidence", 409)
        key = _put(conn, scope, body)
        _put(conn, REGISTER + "/index/" + key, {"scope": scope, "key": key})
        return key


def _manifest(conn, key):
    entry = _get(conn, REGISTER + "/index/" + key)
    check(entry and entry["key"] == key, "Unknown trial", 404)
    value = _get(conn, entry["scope"], key)
    check(value, "Missing registration", 409)
    return Protocol.model_validate(value)


def consume(key, evaluate):
    """Commit the seal before handing the manifest to a reader. Interrupted attempts stay spent."""
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        protocol = _manifest(conn, key)
        check(not _get(conn, SEALED + key), "Holdout already consumed", 409)
        check(providers.now() >= protocol.end, "Holdout has not closed", 409)
        _put(conn, SEALED + key, {"trial": key, "variants": protocol.variants})
    results = {}
    for name in protocol.variants:
        try:
            value = Result.model_validate(evaluate(name, protocol.model_copy(deep=True)))
        except Exception:
            value = Result(status="FAILED", reason="Evaluation failed validation or execution")
        results[name] = value.model_dump()
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return _put(conn, RESULT + key, {"trial": key, "results": results})


def inspect(key):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        data = _manifest(conn, key)
        return dict(id=key, protocol=data.model_dump(), seal=_get(conn, SEALED + key),
                    result=_get(conn, RESULT + key), promotion="BLOCKED", order_authority=False)
