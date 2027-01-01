"""Post-run comparison of independent fixture arms. Never passes adjudication to a planner."""

from collections import Counter, defaultdict
from itertools import pairwise
from math import comb
from typing import Literal

from pydantic import Field, model_validator

from research_backend.app.contracts_v2 import ID, Horizon, Record, Stamp, Venue
from research_backend.app.research_agent import digest

from . import Digest, holm

ARMS = "ABCDE"


class Cell(Record):
    venue: Venue
    instrument: ID
    session: ID
    horizon: Horizon
    cutoff_ms: Stamp
    block: ID

    @model_validator(mode="after")
    def local(self):
        if (self.venue == "FX") != (self.horizon == "session"):
            raise ValueError("Wrong horizon")
        return self


class Observation(Record):
    cell: Cell
    arm: Literal["A", "B", "C", "D", "E"]
    state: Literal["candidate", "no_trigger", "no_candidate", "rejected", "unavailable", "no_outcome"]
    origins: tuple[ID, ...]
    cost: Stamp
    net: int | None
    latency_ms: Stamp
    calls: int = Field(ge=0, le=3)
    receipt: Digest

    @model_validator(mode="after")
    def check(self):
        if len(self.origins) != len(set(self.origins)) or self.state == "unavailable" and self.origins:
            raise ValueError("Duplicate or unavailable origin")
        if self.state in ("unavailable", "no_outcome") and self.net is not None:
            raise ValueError("Missing outcome")
        return self


def _summarize(rows, truth):
    emitted = {(r.cell, origin) for r in rows for origin in r.origins}
    return dict(
        population=len(rows),
        states=dict(Counter(r.state for r in rows)),
        discovered=len(emitted & truth),
        missed=len(truth - emitted),
        false_alarms=len(emitted - truth),
        cost=sum(r.cost for r in rows),
        calls=sum(r.calls for r in rows),
        latency_ms=sum(r.latency_ms for r in rows),
        net_observed=sum(r.net or 0 for r in rows),
        net_missing=sum(r.net is None for r in rows),
        receipts=[r.receipt for r in rows],
    )


def _pair(left, right):
    blocks = defaultdict(int)
    changed = eligible = 0
    for a, b in zip(left, right, strict=True):
        changed += a.state != b.state
        if a.net is not None and b.net is not None:
            blocks[a.cell.block] += b.net - a.net
            eligible += 1
    n = len(blocks)
    wins = sum(v > 0 for v in blocks.values())
    # Conservative one-sided block sign test. Ties count against improvement.
    raw = sum(comb(n, i) for i in range(wins, n + 1)) / 2**n
    return dict(
        changed=changed,
        paired=eligible,
        unpaired=len(left) - eligible,
        blocks=n,
        delta=sum(blocks.values()),
        raw=raw,
        additional_cost=sum(r.cost for r in right) - sum(r.cost for r in left),
    )


def evaluate(market, grid, observations, adjudication, pins):
    grid = tuple(map(Cell.model_validate, grid))
    if not grid or len(set(grid)) != len(grid) or market not in ("INDIA", "FX"):
        raise ValueError("Ambiguous grid")
    need = {"data", "config"} | ({"FX"} if market == "FX" else {"L1", "L2", "S1", "I1"})
    import re

    if not need <= set(pins) or any(
        not isinstance(k, str) or not isinstance(v, str) or not re.fullmatch("[0-9a-f]{64}", v) for k, v in pins.items()
    ):
        raise ValueError("Incomplete lineage")
    if any((c.venue == "FX") != (market == "FX") for c in grid):
        raise ValueError("Mixed markets")
    if set(adjudication) != set(grid) or any(
        type(t) != tuple or len(set(t)) != len(t) or any(type(x) != str or not x for x in t)
        for t in adjudication.values()
    ):
        raise ValueError("Adjudication does not cover grid")
    by_key = {}
    for row in map(Observation.model_validate, observations):
        k = (row.arm, row.cell)
        if k in by_key or row.cell not in adjudication:
            raise ValueError("Duplicate or foreign result")
        by_key[k] = row
    if len(by_key) != len(grid) * 5:
        raise ValueError("Missing arm or case")
    rows = {a: [by_key[a, c] for c in grid] for a in ARMS}
    truth = {(c, o) for c in grid for o in adjudication[c]}
    missed = truth - {(r.cell, o) for r in by_key.values() for o in r.origins}
    arms = {a: _summarize(rows[a], truth) for a in ARMS}
    pairs = {a + b: _pair(rows[a], rows[b]) for a, b in pairwise(ARMS)}
    for pair, adjusted in zip(pairs.values(), holm([p["raw"] for p in pairs.values()]), strict=True):
        pair["adjusted"] = adjusted
    report = dict(
        market=market,
        status="HOLD",
        pins=dict(pins),
        arms=arms,
        pairs=pairs,
        missed_by_all=len(missed),
        eligible_events=len(truth),
        unavailable=[a for a in ARMS if any(r.state == "unavailable" for r in rows[a])],
        ledger=[
            dict(
                cell=c.model_dump(),
                truth=sorted(adjudication[c]),
                outputs=[by_key[a, c].model_dump(exclude={"cell"}) for a in ARMS],
            )
            for c in grid
        ],
    )
    return {**report, "digest": digest(report)}
