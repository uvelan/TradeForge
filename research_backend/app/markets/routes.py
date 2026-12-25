"""Loopback-only connected desk. No broker network requests during credential setup."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import PlainTextResponse, StreamingResponse

from . import data_center, auto_breakout, minute_routing, quote_routing, daily_workspace, kite, diagnostics, acquisition, capture, history, providers, studies, tickets, desk, safety, sources, imports, validation, learning, financials, automation
from . import company_history, eligibility, instrument_registry, rolling, upstox
from . import feature_checks, fundamentals, chart_research
from . import research_routes
from .. import event_routes
from .. import paper_runtime
from .. import paper_charts
from .. import method_catalog
from .. import investment
from .. import walk_routes
from .. import activation_routes
from .. import candidate_trials
from .. import shadow_review
from .. import agent_rank
from .. import agents
from .. import explanation_routes
from .. import holdings
from .. import strategy_compat
from .. import strategy_parity
from .contracts import Selection, Session, Venue, check, valid_symbol

Key = Annotated[str, Path(pattern="^[a-f0-9]{32}$")]
Hash = Annotated[str, Path(pattern="^[a-f0-9]{64}$")]
ORIGINS = {f"http://{host}:{port}" for host in ("localhost", "127.0.0.1")
           for port in (4180, 5173, 8000)}


async def local(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    check(request.url.hostname in {"localhost", "127.0.0.1"} and request.client and
          request.client.host in {"127.0.0.1", "::1"}, "Use the local TradeForge terminal", 403)
    if request.method == "POST":
        if getattr(request.app.state, "desk_preview", False):
            # Keep external calls disabled even when a caller bypasses the preview UI.
            endpoint = request.scope.get("endpoint")
            check(endpoint in (import_day, paper, desk.portfolio_run, desk.discover, desk.facts,
                               desk.screen, desk.analyze, desk.replay_signal, validation.save, validation.walk, sources.compare), "Offline preview operation unavailable", 403)
        origins = {"http://127.0.0.1:4196"} if getattr(request.app.state, "desk_preview", False) else ORIGINS
        origins_seen = request.headers.getlist("origin")
        content_types = request.headers.getlist("content-type")
        check(len(origins_seen) == 1 and origins_seen[0] in origins and
              len(content_types) == 1 and
              content_types[0].split(";")[0].strip().lower() == "application/json",
              "Use a trusted local terminal tab", 403)


router = APIRouter(prefix="/api/markets", dependencies=[Depends(local)])
router.include_router(quote_routing.router)
router.include_router(fundamentals.router)
router.include_router(chart_research.router)
router.include_router(minute_routing.router)
router.include_router(auto_breakout.router)
router.include_router(event_routes.router)
router.include_router(paper_runtime.router)
router.include_router(paper_charts.router)
router.include_router(method_catalog.router)
router.include_router(holdings.router)
router.include_router(investment.router)
router.include_router(walk_routes.router)
router.include_router(activation_routes.router)
router.include_router(candidate_trials.router)
router.include_router(shadow_review.router)
router.include_router(agent_rank.router)
router.include_router(agents.router)
router.include_router(research_routes.router)
router.include_router(explanation_routes.router)
router.include_router(strategy_compat.router)
router.include_router(strategy_parity.router)
router.include_router(desk.router)
router.include_router(daily_workspace.router)
router.include_router(kite.router)
router.include_router(upstox.router)
router.include_router(safety.router)
router.include_router(sources.router)
router.include_router(imports.router)
router.include_router(validation.router)
router.include_router(learning.router)
router.include_router(financials.router)
router.include_router(automation.router)
router.include_router(data_center.router)
router.include_router(acquisition.router)
router.include_router(eligibility.router)
router.include_router(instrument_registry.router)
router.include_router(company_history.router)
router.include_router(rolling.router)
router.include_router(feature_checks.router)
router.include_router(diagnostics.router)


@router.get("/capabilities")
def capabilities():
    return {v: {"provider": providers.lane(v), "configured": providers.configured(v),
                "tickets": tickets.enabled(v)} for v in ("FX", "NSE", "BSE")}


@router.post("/quotes")
async def quotes(selection: Selection):
    identity = providers.identity(selection.venue)
    async with providers.client(selection.venue) as client:
        result = await providers.snapshot(client, selection)
        check(identity == providers.identity(selection.venue), "Session changed. Request a new snapshot.", 409)
        return {"server_ms": providers.now(), "quotes": result}


@router.post("/captures", status_code=201)
async def start(request: Request, spec: capture.Capture):
    return await request.app.state.markets_recorder.start(spec)


@router.get("/captures")
def captures(venue: Venue | None = None):
    return capture.list_sessions(venue)


@router.get("/captures/{key}")
def recording(key: Key):
    return capture.detail(key)


@router.post("/captures/{key}/stop")
async def stop(request: Request, key: Key):
    return await request.app.state.markets_recorder.stop(key)


@router.get("/captures/{key}/quotes.jsonl")
def download(key: Key):
    return StreamingResponse(capture.export(key), media_type="application/x-ndjson", headers={
        "Content-Disposition": f'attachment; filename="market-{key}.jsonl"', "Cache-Control": "no-store",
    })


@router.get("/history")
def catalog(venue: Venue, symbol: str, before: int = Query(2**53 - 1, ge=1, le=2**53 - 1)):
    check(valid_symbol(venue, symbol), "Invalid instrument")
    return history.catalog(venue, symbol, before)


@router.post("/history/provider")
async def provider_day(spec: Session):
    cutoff = providers.now()
    rows = await providers.history(spec)
    return await asyncio.to_thread(history.from_provider, spec, rows, cutoff)


@router.post("/history/csv")
def import_day(spec: history.CSVDay):
    return history.from_csv(spec)


@router.post("/history/recording")
def recorded_day(spec: history.RecordedDay):
    return history.from_recording(spec)


@router.get("/history/{key}")
def read(key: Hash):
    return history.read(key)


@router.get("/history/{key}/candles.csv")
def candles(key: Hash):
    return PlainTextResponse(history.export(key), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="market-{key}.csv"', "Cache-Control": "no-store",
    })


@router.post("/studies")
def paper(req: studies.Study):
    return studies.save(req)


@router.get("/studies/{key}")
def reviews(key: Hash):
    return studies.list_studies(key)


@router.get("/tickets")
def list_tickets(venue: Venue):
    return tickets.recent(venue)


@router.post("/tickets/preview")
async def preview(req: tickets.Ticket):
    return await tickets.preview(req)


@router.post("/tickets/confirm")
async def confirm(cmd: tickets.Confirm):
    return await tickets.confirm(cmd)


@router.post("/tickets/{key}/reconcile")
async def reconcile(key: Key):
    return await tickets.reconcile(key)


@router.post("/positions")
async def positions(venue: Venue):
    async with providers.client(venue) as client:
        if venue != "FX":
            book = await providers.get(client, "/portfolio/positions")
            return [dict(symbol=p["tradingsymbol"], product=p["product"], quantity=p["quantity"],
                         average=str(p["average_price"]), pnl=str(p["pnl"]), currency="INR")
                    for p in book["net"] if p["exchange"] == venue and p["quantity"]]
        book = await providers.get(client, providers.account_path() + "/openPositions")
        return [dict(symbol=p["instrument"], product="PRACTICE", quantity=p[side]["units"],
                     average=p[side]["averagePrice"], pnl=p[side]["unrealizedPL"], currency="account currency")
                for p in book["positions"] for side in ("long", "short") if int(p[side]["units"])]
