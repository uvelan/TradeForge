"""Store only synthetic exercises. Reproduce results before displaying saved runs."""

import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from tradeforge.broker_contracts import Side
from tradeforge.simulated_broker import Scenario, simulate

from . import db
from .analysis_evidence import canonical
from .portfolio_risk import Contract
from .strategy_evidence import fingerprint

router = APIRouter(prefix="/api/learning/broker-exercises")


class Exercise(Contract):
    request_id: str = Field(pattern=r"^[a-f0-9-]{32,36}$")
    scenario: str = Field(min_length=1, max_length=24)
    symbol: Literal["EURUSD", "GBPUSD"]
    side: Literal["BUY", "SELL"]
    units: int = Field(ge=1, le=1_000_000)


def build(request):
    try:
        sim = simulate(
            "SIM-" + request.request_id,
            Scenario(request.scenario),
            request.symbol,
            Side(request.side),
            request.units,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    data = {"request": request.model_dump(), **sim.export()}
    return {**data, "digest": fingerprint(data)}


@router.post("")
def run(request: Exercise):
    data = build(request)
    raw = canonical(data["request"])
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        previous = conn.execute(
            "SELECT request,digest FROM broker_exercises WHERE id=?",
            (request.request_id,),
        ).fetchone()
        if previous:
            if tuple(previous) != (raw, data["digest"]):
                raise HTTPException(409, "Exercise ID or evidence conflict")
        else:
            conn.execute(
                "INSERT INTO broker_exercises VALUES (?,?,?,?)",
                (request.request_id, raw, data["digest"], db.utc_now()),
            )
    return data


@router.get("")
def history(before: int = Query(2**63 - 1, ge=1, le=2**63 - 1)):
    return {
        "scenarios": list(Scenario),
        "items": db.rows(
            """SELECT id,rowid AS cursor,created,
        json_extract(request,'$.scenario') AS scenario,json_extract(request,'$.symbol') AS symbol
        FROM broker_exercises WHERE rowid<? ORDER BY rowid DESC LIMIT 30""",
            (before,),
        ),
    }


@router.get("/{key}")
def replay(key: str):
    row = db.one("SELECT request,digest FROM broker_exercises WHERE id=?", (key,))
    if not row:
        raise HTTPException(404, "Unknown simulation")
    try:
        request = Exercise.model_validate(json.loads(row["request"]))
        data = build(request)
    except (ValueError, HTTPException) as exc:
        raise HTTPException(409, "Cannot reproduce saved exercise") from exc
    if request.request_id != key or data["digest"] != row["digest"]:
        raise HTTPException(409, "Simulation digest mismatch")
    return data
