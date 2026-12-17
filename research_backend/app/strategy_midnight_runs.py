"""Run a saved Midnight strategy version on pinned historical quotes and replay its closed bars."""
from datetime import date, datetime
from functools import lru_cache
import json
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, StrictInt

from scripts.midnight_backtest import evaluate, population
from scripts.midnight_calendar_report import enrich

from . import midnight_calendar
from .config import STORAGE_ROOT
from .db import transaction, utc_now
from .midnight_detector import detect
from .midnight_market import Market, NY, aggregate, session_for, stamp
from .midnight_live import live_evaluation
from .strategy_evidence import fingerprint
from .strategy_midnight import AUTHORITY, METHOD, RULES, input_kind, manifest_path, rules_for, source_inputs
from .strategy_routes import current


router = APIRouter(prefix="/api/strategies/v1")
ROUTE = "/{strategy_id}/midnight-runs"
SPLITS = dict(population(RULES))


class SessionInput(BaseModel, extra="forbid"):
    version: StrictInt = Field(ge=1, le=200)
    symbol: Literal["AUDUSD", "GBPUSD"]
    day: date


@lru_cache(maxsize=8)
def _market(root, manifest_sha256, symbol, rollover):
    # Recheck bytes at construction. The Market validates each referenced partition against this manifest.
    raw = manifest_path().read_bytes()
    if midnight_calendar.sha(raw) != manifest_sha256:
        raise ValueError("The pinned Midnight quote manifest changed")
    return Market(root, json.loads(raw), symbol, rollover=rollover)


def sources(definition, symbol):
    try:
        manifest, pin, calendar = source_inputs(definition["calendar_mode"], definition["input_pin"], definition["variant"])
        if manifest["feed"] != RULES["feed"]:
            raise ValueError("The saved version's inputs differ from the available manifest or calendar")
        root = Path(os.getenv("TRADEFORGE_MIDNIGHT_QUOTES", str(STORAGE_ROOT / "midnight-fvg-quotes-v1")))
        market = _market(root, pin["quote_manifest_sha256"], symbol, pin["version"] == 3)
    except (ValueError, KeyError, OSError) as error:
        raise HTTPException(409, "Pinned Midnight inputs unavailable: " + str(error)) from error
    return market, calendar


def saved_midnight_run(strategy_id, run_id):
    with transaction() as db:
        row = db.execute("""SELECT r.payload FROM strategy_midnight_runs r
            JOIN strategy_versions v ON r.strategy_version_id=v.version_id
            WHERE r.id=? AND v.strategy_id=?""", (run_id, strategy_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Saved Midnight run not found")
    return with_locators(json.loads(row[0]))


def locator(run, case_id, at):
    return "/?" + urlencode(dict(midnight=f'{run["symbol"]}/{run["day"]}/{run["variant"]}', case=case_id,
                                 at=at, run=run["input_pin"]["id"], strategy=run["strategy_id"],
                                 version=run["version"], strategy_run=run["run_id"]), safe="/")


def bind_cases(cases, run):
    for c in cases:
        c["strategy_run_id"] = run["run_id"]
        failure = next((e["at"] for e in c["events"] if e.get("reason") == c.get("first_blocker") and e.get("reason")), None)
        c["inspect_at"] = c.get("decision") or failure or c["arm"]
        c["strategy_replay"] = locator(run, c["id"], c["inspect_at"])


def with_locators(run):
    # Keep legacy keys and stored evidence intact while exposing a verified display label.
    verified = input_kind(run["input_pin"])
    if run["input_kind"] != verified:
        run["recorded_input_kind"] = run["input_kind"]
        run["input_kind"] = verified
    bind_cases(run["cases"], run)
    return run


def evaluate_at(market, symbol, day, variant, at, calendar, pin=None):
    try:
        return evaluate(market, symbol, day, SPLITS[day], rules_for(variant, pin), variant, at, calendar)
    except (OSError, ValueError) as error:
        raise HTTPException(409, "Quote archive unavailable or changed: " + str(error)) from error


def ready_version(strategy_id, number):
    with transaction() as db:
        version = current(db, strategy_id, number)
        latest = current(db, strategy_id)
    d = version["definition"]
    if d.get("method") != METHOD or version["status"] != "READY_FOR_EVALUATION" or latest["status"] == "ARCHIVED":
        raise HTTPException(409, "Select a ready Midnight strategy version")
    return version


def observe_live(version, symbol):
    try:
        return live_evaluation(version, symbol)
    except (RuntimeError, OSError, ValueError) as error:
        raise HTTPException(503, str(error)) from error


@router.get("/{strategy_id}/midnight-live")
def live_run(strategy_id: str, symbol: Literal["AUDUSD", "GBPUSD"], version: int = Query(ge=1, le=200)):
    return observe_live(ready_version(strategy_id, version), symbol)


@router.post(ROUTE)
def create_run(strategy_id: str, body: SessionInput):
    if body.day == datetime.now(NY).date():
        return observe_live(ready_version(strategy_id, body.version), body.symbol)
    return historical_run(strategy_id, body)


def historical_run(strategy_id: str, body: SessionInput):
    if body.day not in SPLITS:
        raise HTTPException(422, "Choose a scheduled research date or today's New York session")
    version = ready_version(strategy_id, body.version)
    d = version["definition"]
    identity = dict(method=METHOD, evaluator_version={"context": 4, "external": 3, "sequential": 2}.get(d["variant"], 1), strategy_id=strategy_id, version=version["version"],
                    version_id=version["version_id"], configuration_fingerprint=version["configuration_fingerprint"],
                    variant=d["variant"], input_pin=d["input_pin"], calendar_mode=d["calendar_mode"], authority=AUTHORITY,
                    symbol=body.symbol, day=body.day.isoformat(),
                    input_kind=input_kind(d["input_pin"]))
    run = dict(**identity, run_id=fingerprint(identity))
    market, calendar = sources(d, body.symbol)
    # Earlier versions included a path-derived label in the hash. Prefer the canonical key,
    # then reuse a historical key for identical semantic inputs if one was already issued.
    keys = [run["run_id"], *(fingerprint(identity | {"input_kind": kind})
                             for kind in ("historical", "fixture") if kind != run["input_kind"])]
    with transaction() as db:
        for key in keys:
            cached = db.execute("SELECT payload FROM strategy_midnight_runs WHERE id=?", (key,)).fetchone()
            if cached:
                return with_locators(json.loads(cached[0]))
    summary, cases = evaluate_at(market, body.symbol, body.day, d["variant"], stamp(body.day, 5) + 60, calendar, d["input_pin"])
    enrich([summary], cases, rules_for(d["variant"], d["input_pin"]), calendar, d["input_pin"])
    bind_cases(cases, run)
    run.update(summary=summary, cases=cases, effective_configuration=d["effective_configuration"])
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        if current(db, strategy_id)["status"] == "ARCHIVED":
            raise HTTPException(409, "Strategy archived while evaluating")
        db.execute("""INSERT INTO strategy_midnight_runs(id,strategy_version_id,created_at,payload)
                      VALUES(?,?,?,?) ON CONFLICT(id) DO NOTHING""",
                   (run["run_id"], version["version_id"], utc_now(), json.dumps(run, separators=(",", ":"), allow_nan=False)))
    return run


@router.get(ROUTE)
def runs(strategy_id: str, version: int = Query(ge=1), limit: int = Query(50, ge=1, le=100),
         paged: bool = False, cursor: str | None = Query(None, min_length=64, max_length=64, pattern="^[0-9a-f]{64}$")):
    with transaction() as db:
        version_id = current(db, strategy_id, version)["version_id"]
        params = [version_id]
        continuation = ""
        if cursor is not None:
            if not paged:
                raise HTTPException(422, "A saved-run cursor requires paged history")
            anchor = db.execute("SELECT created_at FROM strategy_midnight_runs WHERE id=? AND strategy_version_id=?",
                                (cursor, version_id)).fetchone()
            if anchor is None:
                raise HTTPException(422, "Unknown saved-run cursor for this strategy version")
            continuation = "AND (created_at < ? OR (created_at = ? AND id > ?))"
            params.extend((anchor["created_at"], anchor["created_at"], cursor))
        records = [dict(row) for row in db.execute(f"""
            SELECT id AS run_id,created_at,json_extract(payload,'$.symbol') AS symbol,
                   json_extract(payload,'$.day') AS day,json_extract(payload,'$.variant') AS variant
            FROM strategy_midnight_runs WHERE strategy_version_id=? {continuation}
            ORDER BY created_at DESC,id ASC LIMIT ?""", (*params, limit + int(paged)))]
    if not paged:
        return records
    items = records[:limit]
    return {"items": items, "next_cursor": items[-1]["run_id"] if len(records) > limit else None}


@router.get(ROUTE + "/{run_id}")
def get_run(strategy_id: str, run_id: str):
    return saved_midnight_run(strategy_id, run_id)


@router.get(ROUTE + "/{run_id}/replay")
def replay(strategy_id: str, run_id: str, at: int | None = None, case: str | None = None, frame_minutes: int = 3):
    run = saved_midnight_run(strategy_id, run_id)
    if case and not any(c["id"] == case for c in run["cases"]):
        raise HTTPException(404, "Case does not belong to this strategy run")
    day = date.fromisoformat(run["day"])
    start, end = stamp(day), stamp(day, 5)
    if at is None:
        at = stamp(day, 2)
    if not start <= at <= end + 60 or frame_minutes not in (3, 15):
        raise HTTPException(422, "Choose a cutoff inside the session and a 3- or 15-minute frame")
    with transaction() as db:
        d = current(db, strategy_id, run["version"])["definition"]
    symbol, variant = run["symbol"], run["variant"]
    market, calendar = sources(d, symbol)
    # Re-run at the requested cutoff. Slicing the full ledger would reveal pivots, gaps and fills too early.
    _, cases = evaluate_at(market, symbol, day, variant, at, calendar, run["input_pin"])
    enrich([], cases, rules_for(variant, run["input_pin"]), calendar, run["input_pin"])
    bind_cases(cases, run)
    q, minutes, prior = session_for(market, day, variant)
    rules = rules_for(variant, run["input_pin"])
    _, coverage = detect(symbol, day, minutes, q, prior, rules["variants"][variant], rules, variant, at, calendar)
    step = 60 * frame_minutes
    candles = [dict(time=b.t, open=b.o/1e5, high=b.h/1e5, low=b.l/1e5, close=b.c/1e5,
                    volume=b.v, available_at=b.t+step)
               for t in range(start, min(at, end)-step+1, step) if (b := aggregate(minutes, t, step))]
    for c in cases:
        if variant != "baseline":
            c["calendar_evidence"] = c.get("calendar_decision", c["calendar_scan"])
            if variant in ("sequential", "external", "context"):
                c["calendar_evidence"] = next((e["calendar_evidence"] for e in c["events"]
                                               if "calendar_evidence" in e), c["calendar_evidence"])
    return dict(start=start, end=end, cutoff=at, candles=candles, cases=cases, coverage=coverage,
                session=run["summary"]["session"], symbol=symbol, day=run["day"], variant=variant,
                partition=run["summary"]["partition"], feed=RULES["feed"],
                run=run["input_pin"], strategy_run_id=run_id, strategy_id=strategy_id, version=run["version"],
                authority=run["authority"], input_kind=run["input_kind"], availability="modeled at quote time",
                **({"recorded_input_kind": run["recorded_input_kind"]} if "recorded_input_kind" in run else {}),
                calendar=calendar.taxonomy if calendar else "unavailable",
                calendar_status=midnight_calendar.evidence(calendar, (symbol[:3],symbol[3:]), at))


def resolve_strategy_case(run_id, case_id, at):
    with transaction() as db:
        row = db.execute("SELECT payload FROM strategy_midnight_runs WHERE id=?", (run_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Saved Midnight run not found")
    run = with_locators(json.loads(row[0]))
    c = next((item for item in run["cases"] if item["id"] == case_id), None)
    if c is None:
        raise HTTPException(404, "Case does not belong to this strategy run")
    if c.get("decision") != at or not any(e["state"] == "qualified" and e["at"] == at for e in c["events"]):
        raise HTTPException(409, "Only the exact qualified decision can create a strategy plan")
    return {k: run[k] for k in ("strategy_id", "version", "version_id", "variant", "symbol", "run_id",
                                 "authority", "input_kind")} | dict(quote_manifest_sha256=run["input_pin"]["quote_manifest_sha256"], case=c, replay=c["strategy_replay"])
