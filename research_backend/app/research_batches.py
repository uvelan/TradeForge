"""Bounded archive-only evaluations. A request cannot select an active terminal."""

from datetime import date, datetime
from threading import BoundedSemaphore
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictInt

from . import strategy_midnight_runs as midnight
from .arrival_policy import RECORDED_MODE
from .arrival_routes import ReadinessRequest, manifest_detail, readiness
from .smt_causal import StrictSmtRequest, evaluate_strict_smt
from .strategy_evaluation_routes import evaluation_lane
from .strategy_evidence import fingerprint

router = APIRouter(prefix="/api")
batch_lane = BoundedSemaphore(1)


class Batch(BaseModel, extra="forbid"):
    version: StrictInt = Field(ge=1, le=200)
    symbols: list[Literal["GBPUSD", "AUDUSD"]] = Field(min_length=1, max_length=2)
    start: date
    end: date


@router.post("/strategies/v1/{strategy_id}/midnight-batch")
def run_batch(strategy_id: str, body: Batch):
    if (
        len(set(body.symbols)) != len(body.symbols)
        or not 0 <= (body.end - body.start).days < 31
        or body.end >= datetime.now(midnight.NY).date()
    ):
        raise HTTPException(
            422, "Choose distinct pairs and at most 31 past New York dates"
        )
    days = sorted(d for d in midnight.SPLITS if body.start <= d <= body.end)
    if not days:
        raise HTTPException(422, "No scheduled research sessions in this interval")
    if not batch_lane.acquire(blocking=False):
        raise HTTPException(409, "A Midnight batch is already running")
    try:
        version = midnight.ready_version(strategy_id, body.version)
        pin = version["definition"]["input_pin"]
        if midnight.input_kind(pin) == "unrecognized":
            raise HTTPException(409, "Batch requires a recognized source manifest")
        rows = []
        for day in days:
            for symbol in sorted(body.symbols):
                run = midnight.historical_run(
                    strategy_id,
                    midnight.SessionInput(version=body.version, day=day, symbol=symbol),
                )
                if (
                    run["version_id"] != version["version_id"]
                    or run["input_pin"] != pin
                    or run["symbol"] != symbol
                    or run["day"] != day.isoformat()
                ):
                    raise HTTPException(
                        409, "Saved run does not match the requested binding"
                    )
                rows.append(
                    {
                        "day": run["day"],
                        "symbol": symbol,
                        "run_id": run["run_id"],
                        "complete": run["summary"]["complete"],
                        "quotes": run["summary"]["quotes"],
                        "cases": len(run["cases"]),
                        "decisions": sum(
                            c.get("decision") is not None for c in run["cases"]
                        ),
                    }
                )
        evidence = {
            "sessions": rows,
            "version_id": version["version_id"],
            "input_kind": midnight.input_kind(pin),
            "authority": midnight.AUTHORITY,
            "input_pin": pin,
        }
        return {**evidence, "digest": fingerprint(evidence)}
    finally:
        batch_lane.release()


@router.post("/market/arrival/exact-pair")
def exact_pair(body: ReadinessRequest):
    a, b = body.primary, body.comparison
    if (
        not b
        or a.feed_id != b.feed_id
        or a.symbol == b.symbol
        or a.delay_seconds
        or b.delay_seconds
    ):
        raise HTTPException(
            422,
            "Choose two different instruments from the same recorded feed with zero modeled delay",
        )
    for feed in (a, b):
        if not feed.arrival_manifest or feed.source != "MT5_SAVED":
            raise HTTPException(422, "Two sealed MT5 arrival manifests are required")
        manifest = manifest_detail(feed.arrival_manifest)
        if body.cutoff > manifest["cutoff"] or any(
            feed.model_dump()[k] != manifest[k]
            for k in (
                "symbol",
                "feed_id",
                "timeframe",
                "start",
                "end",
                "calendar",
                "partitions",
                "price_basis",
            )
        ):
            raise HTTPException(409, "Manifest scope or cutoff mismatch")
    ready = readiness(body)
    if RECORDED_MODE not in ready.get("joint_modes", []):
        raise HTTPException(
            409,
            "The joint window lacks complete attested arrival evidence at this cutoff",
        )
    with evaluation_lane():
        result = evaluate_strict_smt(
            StrictSmtRequest(
                **body.model_dump(),
                availability_mode=RECORDED_MODE,
                alignment_bars=0,
                period=2,
                confirmation_bars=1,
                limit=100,
            )
        )
    if result["status"] != "EVALUATED" or result["matching_status"] != "EVALUATED":
        raise HTTPException(
            409, result.get("reason") or "Incomplete exact-bar comparison"
        )
    return {
        "evidence": result,
        "eligible": [e["id"] for e in result["current"] if e["current_eligible"]],
        "order_routing": False,
    }
