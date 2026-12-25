"""TradeForge â€” localhost-only API, no execution/trading authority."""
from __future__ import annotations
from datetime import date
from contextlib import asynccontextmanager, nullcontext
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from typing import Literal
from hashlib import sha256
from functools import cache, partial
import asyncio
import json
import logging
from urllib.parse import urlsplit
import uuid
from fastapi import APIRouter, FastAPI, HTTPException, Query, UploadFile, File, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette._utils import get_route_path
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel,Field, model_validator
import httpx
from tradeforge import supervisor_lock
from tradeforge.observation import ObservationOnly, check_store_path
from . import binance
from .db import initialize, rows, one, transaction, utc_now
from .market import mt5_connection, mt5_rates, mt5_recent_deals,mt5_quote,mt5_depth,mt5_symbols,demo_candles,BASE,FRAME_MIN
from .mt5_stream import mt5_stream_hub
from . import broker_heartbeat
from .mt5_session_clock import live_session_candles
from .storage import write_partition, read_partition
from .historical_import import import_bi5
from . import dukascopy_source
from .markets import routes as market_routes, forward as connected_forward
from .markets.capture import Recorder as MarketRecorder
from .markets.rolling import Observer
from .paper_runtime import Worker as PaperWorker
from . import event_mobile
from .reviewed_archives import import_reviewed, candle_origin
import errno
from .legacy_quote_evidence import read_v2_quote_evidence
from .domain import create_trade,get_trade,revise,decline_trade,close_trade,list_trades,analytics,export_ai,import_ai,journal_add,journal_materialize
from .journal_pages import router as journal_page_router, journal_list
from .risk import evaluate
from .backtest import breakout_backtest
from .tick_replay import effective_tick_period, replay_breakout, replay_coverage, validate_bid_extremes
from .schemas import TradePlan,Outcome,ReviewInput,ReviewV1,JournalInput,RiskInput,SignalReference
from . import domain
from .review_integrity import ReviewUploadRoute
from .drawings import router as drawing_router
from .arrival_capture import CaptureManager
from .quote_recording import QuoteRecorder, router as recording_router
from .recording_alerts import router as recording_alerts_router
from . import forward_review, forward_routes, lab_routes, lab_worker, operations, portfolio_routes
from .automation_routes import router as automation_router
from .automation_worker import supervise as supervise_automation
from .recording_watch import supervise as supervise_watches
from .recording_hub import router as recording_hub_router, supervise as supervise_recordings
from .arrival_routes import router as arrival_router
from .ai_review_decisions import router as review_decision_router
from .workspace_routes import router as workspace_router
from .learning import router as learning_router
from . import coach, broker_exercises, plan_assessment, recording_review, execution_studies
from . import research_batches
from .historical_packages import HistoricalReview, import_historical, router as historical_package_router
from .forex_coverage import CoverageSelection, pinned_pane, router as forex_coverage_router
from .month_replay import router as month_router
from .three_candle_backtest import router as three_candle_router
from . import crt_forward
from .decision_reviews import router as decision_review_router
from .strategy_routes import router as strategy_router
from .strategy_midnight_runs import router as saved_midnight_router
from .strategy_evaluation_routes import router as strategy_evaluation_router
from .historical_strategy_routes import router as historical_strategy_router
from .historical_strategy_worker import supervise as supervise_strategy_history
from .indicator_routes import SmtParameters, router as indicator_router, run_smt_monitor, signal_candles, signal_revision
from .indicator_coverage import replay_availability
from .replay_archive import MAX_WINDOW, NoCompleteSlot, WindowTooLarge, replay_catalog, saved_replay_window
from .replay_confluence import inspect_confluence, list_pinned_confluence, pin_confluence
from .replay_crt import inspect_crt
from .replay_hour import inspect_hour
from .replay_structure import inspect_structure_liquidity
from .replay_zones import inspect_zones
from .saved_history import chart_range, tick_partitions, read_tick_partitions, tick_source_manifests


log = logging.getLogger(__name__)
SHUTDOWN_STEP_TIMEOUT = 5.0
SHUTDOWN_CANCEL_TIMEOUT = 2.0
BI5_UPLOAD_MAX_BYTES = 40_000_000
REVIEWED_ARCHIVE_MAX_BYTES = 1_048_576
MULTIPART_OVERHEAD_BYTES = 64 * 1024
DEFAULT_BODY_MAX_BYTES = 4 * 1024 * 1024
FILING_BODY_MAX_BYTES = 24 * 1024 * 1024 + MULTIPART_OVERHEAD_BYTES
FACTS_BATCH_MAX_BYTES = 16 * 1024 * 1024
ROUTE_BODY_LIMITS = {
    "/api/market/import/bi5": BI5_UPLOAD_MAX_BYTES + MULTIPART_OVERHEAD_BYTES,
    "/api/forex/bi5": BI5_UPLOAD_MAX_BYTES + MULTIPART_OVERHEAD_BYTES,
    "/api/market/import/reviewed": REVIEWED_ARCHIVE_MAX_BYTES + MULTIPART_OVERHEAD_BYTES,
    "/api/markets/fundamentals/import": FILING_BODY_MAX_BYTES,
    "/api/markets/facts": FACTS_BATCH_MAX_BYTES,
}
ALLOWED_HOSTS = ("localhost", "127.0.0.1")
ALLOWED_ORIGINS = frozenset({
    "http://127.0.0.1:4180",
    "http://localhost:4180",
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:8000",
    "http://localhost:8000",
})


def _origin_key(raw: str) -> str | None:
    if not raw or raw == "null" or any(ord(ch) <= 0x20 or ord(ch) >= 0x7f or ch in "\\,;?#@" for ch in raw):
        return None
    parsed = urlsplit(raw)
    if parsed.path or parsed.query or parsed.fragment or parsed.username is not None or parsed.password is not None:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    effective_port = port if port is not None else (80 if parsed.scheme == "http" else 443)
    expected_netloc = parsed.hostname if port is None else f"{parsed.hostname}:{effective_port}"
    if parsed.netloc != expected_netloc:
        return None
    return raw


class OriginPolicyMiddleware:
    def __init__(self, app, allowed_origins=ALLOWED_ORIGINS):
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            origins = [
                value.decode("latin-1")
                for name, value in scope.get("headers", ())
                if name.lower() == b"origin"
            ]
            if origins and (len(origins) != 1 or _origin_key(origins[0]) not in self.allowed_origins):
                denied = JSONResponse({"detail": "Untrusted origin"}, status_code=403)
                await denied(scope, receive, send)
                return
        await self.app(scope, receive, send)


class _BodyTooLarge(Exception):
    pass


class BodySizeLimitMiddleware:
    """Enforce declared and streamed HTTP body caps before buffering in routes."""

    def __init__(self, app, default_max_bytes: int = DEFAULT_BODY_MAX_BYTES, route_limits=None):
        self.app = app
        self.default_max_bytes = default_max_bytes
        self.route_limits = {
            path.rstrip("/") or "/": limit
            for path, limit in (ROUTE_BODY_LIMITS if route_limits is None else route_limits).items()
        }

    def _max_bytes(self, path: str) -> int:
        return self.route_limits.get(path.rstrip("/") or "/", self.default_max_bytes)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self._max_bytes(get_route_path(scope))
        content_lengths = [
            value.decode("latin-1").strip()
            for name, value in scope.get("headers", ())
            if name.lower() == b"content-length"
        ]
        if content_lengths:
            parsed_lengths = []
            for raw_length in content_lengths:
                if not raw_length or not raw_length.isascii() or not raw_length.isdigit():
                    invalid = JSONResponse({"detail": "Invalid Content-Length header"}, status_code=400)
                    await invalid(scope, receive, send)
                    return
                normalized = raw_length.lstrip("0") or "0"
                if len(normalized) > len(str(limit)):
                    denied = JSONResponse({"detail": "Request body too large"}, status_code=413)
                    await denied(scope, receive, send)
                    return
                parsed_lengths.append(int(normalized))
            if len(set(parsed_lengths)) != 1:
                invalid = JSONResponse({"detail": "Conflicting Content-Length headers"}, status_code=400)
                await invalid(scope, receive, send)
                return
            if parsed_lengths[0] > limit:
                denied = JSONResponse({"detail": "Request body too large"}, status_code=413)
                await denied(scope, receive, send)
                return

        received = 0
        exceeded = False
        response_started = False

        async def limited_receive():
            nonlocal received, exceeded
            if exceeded:
                raise _BodyTooLarge()
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                received += len(body)
                if received > limit:
                    exceeded = True
                    raise _BodyTooLarge()
            return message

        async def tracked_send(message):
            nonlocal response_started
            if exceeded and not response_started:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _BodyTooLarge:
            pass
        if exceeded and not response_started:
            denied = JSONResponse({"detail": "Request body too large"}, status_code=413)
            await denied(scope, receive, send)


async def _run_shutdown_step(name: str, coro, timeout: float = SHUTDOWN_STEP_TIMEOUT) -> None:
    try:
        await asyncio.wait_for(coro, timeout=timeout)
    except TimeoutError:
        log.warning("Shutdown step %s timed out after %.1fs", name, timeout)
    except asyncio.CancelledError:
        current = asyncio.current_task()
        if current is not None and current.cancelling() > 0:
            raise
        log.warning("Shutdown step %s was cancelled", name)
    except Exception:
        log.exception("Shutdown step %s failed", name)


async def _await_tasks(
    name: str,
    tasks: tuple[asyncio.Task, ...],
    *,
    timeout: float = SHUTDOWN_STEP_TIMEOUT,
    cancel_timeout: float = SHUTDOWN_CANCEL_TIMEOUT,
    cancel_first: bool | tuple[asyncio.Task, ...] = False,
) -> None:
    already_cancelled = {task for task in tasks if task.cancelling() > 0}
    to_cancel = tasks if cancel_first is True else (cancel_first if cancel_first else ())
    for task in to_cancel:
        if not task.done() and task not in already_cancelled:
            task.cancel()
            already_cancelled.add(task)
    pending = {task for task in tasks if not task.done()}
    cancelled_pending = pending & already_cancelled
    coop_pending = pending - already_cancelled
    if cancelled_pending:
        _, still_cancelled = await asyncio.wait(cancelled_pending, timeout=cancel_timeout)
        if still_cancelled:
            log.warning("Shutdown tasks %s did not finish %.1fs after cancel", name, cancel_timeout)
    coop_pending = {task for task in coop_pending if not task.done()}
    if coop_pending:
        _, coop_pending = await asyncio.wait(coop_pending, timeout=timeout)
    if coop_pending:
        log.warning("Shutdown tasks %s timed out after %.1fs; cancelling", name, timeout)
        newly_cancelled = set()
        for task in coop_pending:
            if not task.done() and task not in already_cancelled and task.cancelling() == 0:
                task.cancel()
                already_cancelled.add(task)
                newly_cancelled.add(task)
        if newly_cancelled:
            _, still_pending = await asyncio.wait(newly_cancelled, timeout=cancel_timeout)
            if still_pending:
                log.warning("Shutdown tasks %s did not finish %.1fs after cancel", name, cancel_timeout)
    done = [task for task in tasks if task.done()]
    if done:
        results = await asyncio.gather(*done, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                log.error("Shutdown task %s failed: %s", name, type(result).__name__)


@asynccontextmanager
async def lifespan(app:FastAPI):
    from .db import DATABASE
    with supervisor_lock.api_owner(DATABASE.parent):
        # Only the owner may inspect transient SQLite sidecars. Validate before opening a store.
        check_store_path(DATABASE.parent.resolve() / DATABASE.name)
        initialize()
        if supervisor_lock.managed():
            # Legacy loops stay off. Local work requires a current watchdog
            # acknowledgement and an explicit ownership transfer.
            from . import venue_status
            async with venue_status.workers():
                yield
        else:
            async with manual_workers(app):
                yield


@asynccontextmanager
async def manual_workers(app:FastAPI):
    market_routes.providers.load_kite()
    market_routes.providers.load_upstox()
    journal_materialize()
    app.state.smt_monitor = {}
    app.state.arrival_capture = CaptureManager()
    app.state.broker_monitor = broker_heartbeat.Monitor()
    app.state.quote_recorder = QuoteRecorder(app.state.broker_monitor)
    app.state.markets_recorder = MarketRecorder()
    app.state.rolling = Observer(app=app)
    app.state.paper_worker = PaperWorker(app.state.rolling)
    stop = asyncio.Event()
    connected = asyncio.create_task(connected_forward.supervise(stop))
    routine = asyncio.create_task(market_routes.automation.supervise(stop))
    collector = asyncio.create_task(market_routes.data_center.supervise(stop))
    forward = asyncio.create_task(forward_routes.supervise(stop))
    eurusd_forward = asyncio.create_task(crt_forward.supervise(stop))
    lab = asyncio.create_task(lab_worker.supervise(stop))
    portfolio = asyncio.create_task(portfolio_routes.supervise(stop))
    automation = asyncio.create_task(supervise_automation(stop))
    watches = asyncio.create_task(supervise_watches(stop))
    ops = asyncio.create_task(operations.supervise(app.state.quote_recorder, stop))
    schedule = asyncio.create_task(supervise_recordings(app.state.quote_recorder, stop))
    monitor = asyncio.create_task(run_smt_monitor(stop, app.state.smt_monitor))
    history = asyncio.create_task(supervise_strategy_history(stop))
    mobile = asyncio.create_task(event_mobile.supervise(stop))
    paper = asyncio.create_task(app.state.paper_worker.run(stop))
    from .candidate_trials import Worker as TrialWorker
    app.state.trial_worker = TrialWorker()
    trials = asyncio.create_task(app.state.trial_worker.run(stop))
    from .shadow_review import Worker as ShadowWorker
    app.state.shadow_worker = ShadowWorker()
    shadow = asyncio.create_task(app.state.shadow_worker.run(stop))
    from .agent_rank import Worker as RankWorker
    app.state.rank_worker = RankWorker()
    ranking = asyncio.create_task(app.state.rank_worker.run(stop))
    from .walk_review import Worker as WalkWorker
    app.state.walk_worker = WalkWorker()
    walking = asyncio.create_task(app.state.walk_worker.run(stop))
    from .paper_activation import Worker as ActivationWorker
    app.state.activation_worker = ActivationWorker()
    activation = asyncio.create_task(app.state.activation_worker.run(stop))
    try:
        await app.state.rolling.resume()
        yield
    finally:
        stop.set()
        outer_cancel: asyncio.CancelledError | None = None
        capture_stopped = False
        history_awaited = False

        async def _run_optional(factory):
            nonlocal outer_cancel
            if outer_cancel is not None:
                return
            try:
                await factory()
            except asyncio.CancelledError as exc:
                current = asyncio.current_task()
                if current is not None and current.cancelling() > 0:
                    outer_cancel = exc
                else:
                    log.warning("Shutdown step was cancelled internally")

        async def _stop_capture():
            nonlocal capture_stopped
            await _run_shutdown_step(
                "arrival_capture",
                app.state.arrival_capture.stop(),
                timeout=SHUTDOWN_STEP_TIMEOUT * 1.2,
            )
            capture_stopped = True

        async def _stop_history():
            nonlocal history_awaited
            await _await_tasks("history", (history,))
            history_awaited = True

        try:
            await _run_optional(lambda: _await_tasks("paper_workers", (paper, trials, shadow, ranking, walking, activation)))
            await _run_optional(lambda: _run_shutdown_step("rolling", app.state.rolling.shutdown()))
            # A stalled delivery must not hold the recording and account shutdown path.
            await _run_optional(lambda: _await_tasks("mobile", (mobile,), cancel_first=True))
            await _run_optional(lambda: _await_tasks("routine_collector", (routine, collector), cancel_first=(routine,)))
            await _run_optional(lambda: _run_shutdown_step("safety_monitor", market_routes.safety.monitor.shutdown()))
            await _run_optional(lambda: _run_shutdown_step("markets_recorder", app.state.markets_recorder.shutdown()))
            await _run_optional(lambda: _run_shutdown_step("quote_recorder", app.state.quote_recorder.shutdown()))
            await _run_optional(lambda: _run_shutdown_step("broker_monitor", app.state.broker_monitor.shutdown()))
            await _run_optional(lambda: _await_tasks("schedule", (schedule,)))
            await _run_optional(lambda: _await_tasks("ops", (ops,)))
            await _run_optional(lambda: _await_tasks("watches", (watches,)))
            await _run_optional(lambda: _await_tasks("automation", (automation,)))
            await _run_optional(lambda: _await_tasks("portfolio", (portfolio,)))
            await _run_optional(lambda: _await_tasks("lab", (lab,)))
            await _run_optional(lambda: _await_tasks("forward", (forward,)))
            await _run_optional(lambda: _await_tasks("eurusd_forward", (eurusd_forward,)))
            await _run_optional(lambda: _await_tasks("connected", (connected,)))
            await _run_optional(_stop_capture)
            await _run_optional(lambda: _await_tasks("monitor", (monitor,)))
            await _run_optional(_stop_history)
        finally:
            if not capture_stopped or not history_awaited:
                current = asyncio.current_task()
                uncancelled = 0
                if current is not None:
                    while current.cancelling() > 0:
                        current.uncancel()
                        uncancelled += 1
                try:
                    if not capture_stopped:
                        await _stop_capture()
                    if not history_awaited:
                        await _stop_history()
                finally:
                    if current is not None and uncancelled:
                        for _ in range(uncancelled):
                            current.cancel()
            if outer_cancel is not None:
                raise outer_cancel
app=FastAPI(title='TradeForge Local API',version='0.1.0',lifespan=lifespan)
app.add_middleware(ObservationOnly, research=True)
from .plan_paper import router as paper_router
app.include_router(paper_router)
app.include_router(indicator_router)
app.include_router(arrival_router)
app.include_router(recording_router)
app.include_router(broker_heartbeat.router)
app.include_router(recording_hub_router)
app.include_router(automation_router)
app.include_router(portfolio_routes.router)
app.include_router(lab_routes.router)
app.include_router(forward_review.router)
app.include_router(forward_routes.router)
app.include_router(operations.router)
app.include_router(recording_alerts_router)
app.include_router(review_decision_router)
app.include_router(drawing_router)
app.include_router(workspace_router)
app.include_router(journal_page_router)
app.include_router(learning_router)
app.include_router(coach.router)
app.include_router(research_batches.router)
app.include_router(plan_assessment.router)
app.include_router(recording_review.router)
app.include_router(execution_studies.router)
app.include_router(dukascopy_source.router)
app.include_router(market_routes.router)
app.include_router(broker_exercises.router)
app.include_router(decision_review_router)
from .statement_routes import router as statement_router
app.include_router(statement_router)
from .midnight_routes import router as midnight_router
app.include_router(midnight_router)
from .midnight_continuation_api import router as continuation_router
app.include_router(continuation_router)
from .midnight_regime_api import router as regime_router
app.include_router(regime_router)
from .midnight_monitor_api import router as monitor_router
app.include_router(monitor_router)
app.include_router(month_router)
app.include_router(three_candle_router)
app.include_router(crt_forward.router)
app.include_router(forex_coverage_router)
app.include_router(historical_package_router)
app.include_router(strategy_router)
app.include_router(saved_midnight_router)
app.include_router(strategy_evaluation_router)
app.include_router(historical_strategy_router)
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(CORSMiddleware,allow_origins=['http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:4180','http://localhost:4180'],allow_credentials=False,allow_methods=['GET','POST'],allow_headers=['Content-Type'])
app.add_middleware(OriginPolicyMiddleware, allowed_origins=ALLOWED_ORIGINS)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)


from .routers.health_overview import router as health_overview_router, health, overview
from .routers.datasets_market import (
    MT5Import,
    broker_depth,
    broker_symbols,
    dataset_coverage,
    datasets,
    datasets_router,
    import_deals,
    import_dukascopy_bi5,
    import_mt5,
    import_reviewed_archive,
    imported_deals,
    market_candles,
    market_router,
    market_status,
    quote,
    stream_mt5_market,
)
from .routers.plans_trades import (
    NoTrade,
    create,
    detail,
    midnight_plan_draft,
    no_trade,
    record_outcome,
    risk,
    router as plans_trades_router,
    stats,
    trades,
    update_plan,
)
from .routers.ai_journal import (
    create_export,
    download_ai,
    download_review_original,
    import_review,
    journal,
    journal_download,
    journal_trade_decisions,
    list_packages,
    new_journal,
    packages_router as ai_packages_router,
    review_upload,
    reviews,
    router as ai_journal_router,
)
from .routers.backtest_analytics import (
    BacktestRequest,
    backtest,
    backtest_runs,
    load_backtest,
    router as backtest_analytics_router,
    run_quotes,
    save_backtest,
)

app.include_router(health_overview_router)
app.include_router(market_router)


def saved_market_candles(symbol,timeframe,source,limit,start,end,range_domain=None,clip_at=None):
    provider=source.split('_')[0]
    try:
        step = FRAME_MIN[timeframe] * 60
        result = chart_range(provider, symbol, timeframe, start, end, step, limit, range_domain=range_domain, clip_at=clip_at)
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except (ValueError, RuntimeError, OSError) as error:
        raise HTTPException(409, str(error)) from error
    return {"source":source, "synthetic":False, "source_completeness":"UNVERIFIED", **result,
            **(live_session_candles(result["candles"],timeframe,result) if source=="MT5_SAVED" else {})}


app.include_router(plans_trades_router)
app.include_router(ai_packages_router)
app.include_router(review_upload)
app.include_router(ai_journal_router)
app.include_router(datasets_router)
app.include_router(backtest_analytics_router)


def calculate_backtest(request: BacktestRequest):
    symbol,timeframe,source = request.symbol,request.timeframe,request.source
    start,end,target_r = request.start,request.end,request.target_r
    tick_dataset_id = request.tick_dataset_id
    if request.tick_archive_range and (tick_dataset_id is not None or not source.endswith("_SAVED")):
        raise HTTPException(422, "Choose either a single tick partition or matching saved range ticks")
    tick_enabled = tick_dataset_id is not None or request.tick_archive_range
    m=market_candles(symbol,timeframe,source,limit=700,start=start,end=end)
    coverage = m.get("coverage")
    if coverage and ((not tick_enabled and coverage["gaps"])
                     or (start is not None and coverage["truncated"])):
        raise HTTPException(422, "Select a complete archive range of at most 700 candles for this backtest")
    try:
        if not tick_enabled:
            result=breakout_backtest(m['candles'],target_r)
        else:
            if m["price_basis"] != "BID":
                raise ValueError("Tick replay requires saved bid candles")
            step = FRAME_MIN[timeframe] * 60
            if not m["candles"]:
                raise ValueError("No saved bid candles in the selected range")
            period = effective_tick_period(m)
            if request.tick_archive_range:
                datasets = tick_partitions(source.removesuffix("_SAVED"), symbol, m["feed_id"],
                                           *period)
            else:
                dataset = one("SELECT * FROM datasets WHERE id=?", (tick_dataset_id,))
                if (not dataset or dataset["kind"] != "ticks" or dataset["symbol"] != symbol
                        or dataset["provider"] + "_SAVED" != source or dataset["feed_id"] != m.get("feed_id")
                        or dataset["price_basis"] != "BID_ASK_UNITS"):
                    raise ValueError("Choose saved bid candles and a bid/ask tick partition from the same feed and symbol")
                datasets = [dataset]
            manifests = tick_source_manifests(datasets)
            ticks = read_tick_partitions(datasets, source_manifests=manifests, execution_only=True, period=period)
            validate_bid_extremes(m["candles"], ticks, step)
            audit = replay_coverage(m, ticks, source.removesuffix("_SAVED"), symbol, step, request.max_quote_gap_seconds)
            result = replay_breakout(m["candles"], ticks, step, target_r,
                                     slip_bps=request.slippage_bps, commission_bps=request.commission_bps,
                                     max_quote_gap_seconds=request.max_quote_gap_seconds, coverage=audit)
            result["replay_coverage"] = audit
            result["execution_model"].update(version=3, ordering="UTC_MS_SOURCE_ORDINAL_V2")
            if coverage and coverage["gaps"]:
                result["candle_gaps"] = coverage["gaps"]
            tick_lineage = [{"id": part["id"], "sha256": part["sha256"]} for part in datasets]
            result["lineage"] = {"candle_partitions": m["partitions"], "tick_partitions": tick_lineage,
                                 "source_manifests": list(manifests.values())}
            if tick_dataset_id is not None:
                result["lineage"]["tick_partition"] = tick_lineage[0]
    except (ValueError, RuntimeError, OSError, KeyError) as error:
        raise HTTPException(422, str(error)) from error
    result.update({'source':source,'synthetic':m['synthetic'],'symbol':symbol,'timeframe':timeframe})
    return {"schema_version":1,"engine_version":2,"parameters":request.model_dump(mode="json"),
            "market":m,"result":result}


def run_summary(row: dict) -> dict:
    return {"id": row["id"],"created_at":row["created_at"],**json.loads(row["summary"])}


def persist_backtest(snapshot):
    encoded = json.dumps(snapshot,sort_keys=True,separators=(",",":"),allow_nan=False)
    run_id = sha256(encoded.encode()).hexdigest()
    result = snapshot["result"]
    summary = {key:result[key] for key in ("count","expectancy_r","source","timeframe","symbol","synthetic")}
    summary["model"] = "TICK" if "execution_model" in result else "OHLC"
    with transaction() as db:
        db.execute("INSERT INTO backtest_runs VALUES (?,?,?,?) ON CONFLICT(id) DO NOTHING",
                   (run_id,json.dumps(summary),encoded,utc_now()))
    return load_backtest(run_id)


class ReplayView(BaseModel):
    view: str = Field(pattern=r"^(comparison|[234])$")
    symbol: str = Field(min_length=1,max_length=64)
    timeframe: str = Field(min_length=2,max_length=4)


class ReplayRequest(BaseModel):
    range_domain: Literal["UTC"] | None = None
    smt_rules: SmtParameters | None = None
    symbol: str = Field(min_length=1,max_length=64)
    timeframe: str = Field(min_length=2,max_length=4)
    source: str = Field(max_length=30)
    start: int | None = Field(None,ge=0)
    end: int | None = Field(None,ge=0)
    window_bars: int | None = Field(default=None, strict=True, ge=1, le=MAX_WINDOW)
    views: list[ReplayView] = Field(default_factory=list,max_length=4)
    coverage_selection: CoverageSelection | None = None
    signal_reference: SignalReference | None = None
    @model_validator(mode="after")
    def paired_range(self):
        if (self.start is None) != (self.end is None) or self.start is not None and self.start>=self.end:
            raise ValueError("Replay range requires an ordered start and end")
        if self.window_bars is not None and (self.signal_reference or self.source not in {"MT5_SAVED","DUKASCOPY_SAVED"}):
            raise ValueError("Native replay windows require a saved candle source")
        if len({view.view for view in self.views}) != len(self.views):
            raise ValueError("Duplicate replay view")
        if self.coverage_selection and (
            self.source!="DUKASCOPY_SAVED" or self.symbol!="EURUSD" or self.timeframe!="M5"
            or self.window_bars is None or self.start is None or self.end-self.start>3600
            or self.start%300 or self.end%300 or self.end>datetime.now(timezone.utc).timestamp()
            or not any(v.view=="comparison" and v.symbol=="GBPUSD" and v.timeframe=="M5" for v in self.views)
        ):
            raise ValueError("Coverage replay requires the inspected EURUSD/GBPUSD M5 interval and comparison pane")
        return self


class ReplaySelection(BaseModel):
    view: Literal["primary", "comparison", "2", "3", "4"]
    time: int = Field(ge=0, strict=True)


class ReplayCheckpoint(BaseModel):
    selected: ReplaySelection | None = None
    position:int = Field(ge=0,le=MAX_WINDOW)
    bookmarks:list[int] = Field(default_factory=list,max_length=50)


def captured_replay(request:ReplayRequest,symbol:str,timeframe:str,cutoff:int,catalog=None):
    if timeframe not in FRAME_MIN:
        raise HTTPException(422,"Unsupported replay timeframe")
    step = FRAME_MIN[timeframe]*60
    start,end=request.start,request.end
    if start is not None and catalog is None:
        if request.range_domain != "UTC":
            start = start//step*step
            end = (end+step-1)//step*step
        if request.source != "MT5_SAVED" and request.range_domain != "UTC":
            end = min(end, cutoff//step*step)
        if end <= start:
            raise HTTPException(422,"No completed window for this replay timeframe")
    if catalog is not None:
        selection = request.coverage_selection
        if selection and symbol in ("EURUSD","GBPUSD") and timeframe=="M5":
            return pinned_pane(catalog,symbol,start,end,selection.feed_id,getattr(selection,symbol),request.window_bars)
        try:
            result = saved_replay_window(catalog, request.source.removesuffix("_SAVED"), symbol, timeframe,
                                         start, end, step, request.window_bars, cutoff, range_domain=request.range_domain)
        except WindowTooLarge:
            raise
        except NoCompleteSlot as error:
            raise HTTPException(422, str(error)) from error
        except FileNotFoundError as error:
            raise HTTPException(404, str(error)) from error
        except (OSError, RuntimeError, ValueError) as error:
            raise HTTPException(409, str(error)) from error
        return {**result, "source": request.source, "source_completeness": "UNVERIFIED", "synthetic": False,
                "latest_unconfirmed": False, "symbol": symbol, "timeframe": timeframe}
    if start is not None and request.source.endswith("_SAVED"):
        market = saved_market_candles(symbol, timeframe, request.source, 600, start, end,
                                 range_domain=request.range_domain, clip_at=cutoff)
    else:
        market=market_candles(symbol,timeframe,request.source,limit=600,include_latest=(request.source=="MT5"),
                              start=start,end=end)
    if request.source == "MT5_SAVED":
        market = {k:v for k,v in market.items() if k != "session_clock_zone"}
        market["candles"] = [{k:v for k,v in bar.items() if k != "session_utc_open"} for bar in market["candles"]]
    from .indicator_coverage import closed_candle_receipt
    from .mt5_session_clock import received_by
    bars = []
    for bar in market["candles"]:
        if request.source.endswith("_SAVED"):
            available = closed_candle_receipt(bar, step)
            if not bar.get("closed", True):
                continue
        else:
            available = replay_availability(bar, step)
        observed = (received_by(available, cutoff, market.get("feed_id"))
                    if request.source == "MT5_SAVED" else available <= cutoff)
        if observed:
            bars.append({**bar, "available_at": available})
    if any(right["time"]<=left["time"]
           for left,right in zip(bars,bars[1:])):
        raise HTTPException(409,"Replay candle timestamps are inconsistent")
    return {**market,"candles":bars,"latest_unconfirmed":False,"symbol":symbol,"timeframe":timeframe}


@app.post('/api/replay/sessions',status_code=201)
def create_replay(request:ReplayRequest):
    clock = int(datetime.now(timezone.utc).timestamp())
    if request.source not in {"DEMO","MT5","MT5_SAVED","DUKASCOPY_SAVED"}:
        raise HTTPException(422,"Replay requires a supported closed-candle source")
    panes = {}
    if request.signal_reference:
        reference=request.signal_reference
        event=signal_revision(reference.event_key,reference.status)
        provenance=event["provenance"]
        primary,comparison=provenance["primary"],provenance["comparison"]
        if (request.symbol,request.timeframe,request.source)!=(primary["symbol"],provenance["timeframe"],primary["source"]):
            raise HTTPException(422,"Replay context differs from linked signal")
        if request.views or request.start is not None or request.smt_rules is not None:
            raise HTTPException(422,"Recorded signal replay uses its original capture boundaries")
        captures=signal_candles(reference.event_key,reference.status)
        def pane(side:dict, bars:list[dict]):
            return {**side,"candles":bars,"timeframe":request.timeframe,"synthetic":False,"latest_unconfirmed":False}
        market=pane(primary,captures["primary"])
        panes["comparison"]=pane(comparison,captures["comparison"])
    else:
        try:
            catalog_context = replay_catalog() if request.window_bars is not None else nullcontext()
            with catalog_context as catalog:
                capture = partial(captured_replay, request, cutoff=clock, catalog=catalog)
                if catalog is not None:
                    capture = cache(capture)  # Identical native panes share a single verified read in this request.
                market = capture(request.symbol, request.timeframe)
                if market.get("coverage",{}).get("truncated") and request.start is not None:
                    raise HTTPException(422,"Choose a replay range of at most 600 primary candles")
                for view in request.views:
                    try:
                        panes[view.view] = capture(view.symbol, view.timeframe)
                    except HTTPException as error:
                        if (request.coverage_selection and view.view=="comparison") or error.status_code not in (404,409,422,503):
                            raise
                        panes[view.view] = {"symbol":view.symbol,"timeframe":view.timeframe,"error":str(error.detail)}
        except WindowTooLarge as error:
            raise HTTPException(422, str(error)) from error
        except (OSError, RuntimeError, ValueError) as error:
            raise HTTPException(409, str(error)) from error
    if not market["candles"]:
        raise HTTPException(422,"No completed replay candles")
    if not request.window_bars and not request.signal_reference:
        # Validate every pane and the primary size before suggesting arrival playback.
        for pane in (market, *panes.values()):
            bars = pane.get("candles", [])
            if any(b["available_at"] < a["available_at"] for a,b in zip(bars,bars[1:])):
                recoverable = (request.start is not None and request.source.endswith("_SAVED")
                               and not any(p.get("error") or p.get("coverage", {}).get("truncated")
                                           for p in panes.values()))
                headers = {"X-Replay-Error":"NON_PREFIX_RECEIPTS"} if recoverable else None
                raise HTTPException(409,"Replay candle timestamps are inconsistent",headers=headers)
    settings = request.model_dump(exclude={"window_bars"} if request.window_bars is None else set())
    if request.range_domain is None:
        settings.pop("range_domain")
    if request.smt_rules is None:
        settings.pop("smt_rules")
    if request.coverage_selection is None:
        settings.pop("coverage_selection")
    return store_replay(request.symbol,request.timeframe,request.source,settings,market,panes)


def store_replay(symbol,timeframe,source,settings,market,panes):
    snapshot = {"schema_version":1,"request":settings,"market":market,"views":panes}
    encoded=json.dumps(snapshot,sort_keys=True,separators=(",",":"),allow_nan=False)
    session_id=sha256(encoded.encode()).hexdigest()
    with transaction() as db:
        db.execute("INSERT INTO replay_sessions VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
                   (session_id,symbol,timeframe,source,encoded,utc_now()))
    return replay_session(session_id)


@app.get('/api/replay/sessions')
def list_replays(symbol:str=Query(max_length=64),timeframe:str=Query(max_length=4),source:str=Query(max_length=30)):
    return rows("""SELECT session.id,session.created_at,checkpoint.position,checkpoint.updated_at FROM replay_sessions session
                 JOIN replay_checkpoints checkpoint ON checkpoint.session_id=session.id
                 WHERE session.symbol=? AND session.timeframe=? AND session.source=?
                 ORDER BY checkpoint.updated_at DESC,session.id LIMIT 20""",(symbol,timeframe,source))


def replay_bar_available(pane, bar):
    return bar.get("available_at") or bar["time"] + FRAME_MIN[pane["timeframe"]] * 60


def checkpoint_cutoff(market, position):
    clock = market.get("replay_cutoffs")
    if clock:
        return clock[position]
    return replay_bar_available(market, market["candles"][position])


def selection_available_at(session, view, time):
    pane = session["market"] if view == "primary" else session["views"].get(view, {})
    return next((replay_bar_available(pane, bar) for bar in pane.get("candles", []) if bar["time"] == time), None)


@app.get('/api/replay/last-checkpoint')
def last_forex_checkpoint():
    row=one("""SELECT s.id FROM replay_sessions s JOIN replay_checkpoints c ON s.id=c.session_id
        WHERE s.source='DUKASCOPY_SAVED' AND s.symbol IN ('EURUSD','GBPUSD')
        ORDER BY c.updated_at DESC,c.rowid DESC LIMIT 1""",())
    if not row:
        return None
    session=replay_session(row["id"])
    market=session["market"]
    checkpoint=session["checkpoint"]
    pos=checkpoint["position"]
    if not market["candles"]:
        raise HTTPException(409,"Saved replay has no primary candle")
    cutoff=checkpoint_cutoff(market, pos)
    selected=checkpoint.get("selected")
    if not selected:
        visible=[b["time"] for b in market["candles"] if replay_bar_available(market, b)<=cutoff]
        if not visible:
            raise HTTPException(409,"Saved checkpoint has no available primary candle")
        selected={"view":"primary","time":max(visible)}
    return dict(symbol=market["symbol"],timeframe=market["timeframe"],source=market["source"],cutoff=cutoff,
                decision=dict(session_id=session["id"],position=pos,**selected))


@app.get('/api/replay/sessions/{session_id}')
def replay_session(session_id:str):
    row=one("SELECT * FROM replay_sessions WHERE id=?",(session_id,))
    if not row:
        raise HTTPException(404,"Replay session unavailable")
    if sha256(row["payload"].encode()).hexdigest()!=session_id:
        raise HTTPException(409,"Replay session checksum mismatch")
    checkpoint=one("""SELECT c.position,c.bookmarks,s.view,s.candle_time FROM replay_checkpoints c
                   LEFT JOIN replay_selections s USING(session_id) WHERE c.session_id=?""",(session_id,))
    session = json.loads(row["payload"])
    domain.validate_saved_replay(session)
    if checkpoint:
        selected = checkpoint.pop("view")
        time = checkpoint.pop("candle_time")
        checkpoint["bookmarks"] = json.loads(checkpoint["bookmarks"])
        if selected is not None:
            available = selection_available_at(session, selected, time)
            if available is not None and available <= checkpoint_cutoff(session["market"], checkpoint["position"]):
                checkpoint["selected"] = {"view": selected, "time": time}
    if session["request"].get("source", session["market"].get("source")) == "MT5_SAVED":
        for pane in (session["market"], *session["views"].values()):
            if pane.get("candles"):
                pane.update(live_session_candles(pane["candles"], pane["timeframe"], pane))
                from .mt5_session_clock import archived_availability
                pane["candles"] = [dict(b,session_utc_available_at=archived_availability(b,pane["timeframe"],pane)) for b in pane["candles"]]
                pane["clock_domain"] = "MT5_BROKER_LABEL"
                if pane.get("replay_cutoffs"):
                    from .mt5_session_clock import replay_position_utc
                    pane["replay_cutoffs_utc"] = [replay_position_utc(pane,t) for t in pane["replay_cutoffs"]]
    reference = session["request"].get("signal_reference")
    if reference:
        revision = signal_revision(reference["event_key"], reference["status"])
        if revision.get("provenance", {}).get("authority") == "VERIFIED_MT5_CAPTURE":
            # Derive display metadata after validating the original bytes. Session IDs and checkpoints stay stable.
            session["signal_knowledge_available_at_utc"] = revision.get("knowledge_available_at_utc")
            for pane in (session["market"], session["views"]["comparison"]):
                pane.update(live_session_candles(pane["candles"], pane["timeframe"], pane))
                pane["clock_domain"] = "MT5_BROKER_LABEL"
        if revision.get("rules"):
            rules = revision["rules"]
            if "relationship" not in rules:
                # Pin the recorded convention even when today's automatic choice differs.
                rules = {**rules, "relationship": revision.get("relationship", "POSITIVE")}
            session["signal_rules"] = rules
    return {"id": session_id, **session, "checkpoint": checkpoint}



@app.post('/api/replay/sessions/{session_id}/london-workspace')
def open_london_workspace(session_id: str):
    from .london_workspace import workspace_lanes
    session = replay_session(session_id)
    ref = session["request"].get("signal_reference")
    if not ref:
        raise HTTPException(422,"Open an exact recorded signal first")
    revision = signal_revision(ref["event_key"],ref["status"])
    original = signal_candles(ref["event_key"],ref["status"])
    try:
        lanes,cutoff,start,end = workspace_lanes(session,revision,original)
    except (ValueError,RuntimeError,OSError) as error:
        raise HTTPException(409,str(error)) from error
    settings = dict(symbol="EURUSD",timeframe="M1",source="DUKASCOPY_SAVED",start=start,end=end,window_bars=5000,
                    views=[dict(view="comparison",symbol="GBPUSD",timeframe="M1")],
                    london_origin=dict(session_id=session_id,signal_reference=ref,cutoff=cutoff))
    if revision.get("rules"):
        settings["smt_rules"]=revision["rules"]
    native=store_replay("EURUSD","M1","DUKASCOPY_SAVED",settings,lanes["primary"],{"comparison":lanes["comparison"]})
    return dict(session_id=native["id"],view="primary",time=cutoff-60,position=lanes["primary"]["replay_cutoffs"].index(cutoff))


@app.get('/api/replay/sessions/{session_id}/london-setup')
def replay_london_setup(session_id: str, cutoff: int = Query(ge=0), require_sweep: bool = False):
    from .london_setup import evaluate
    session = replay_session(session_id)
    request, market = session["request"], session["market"]
    if (request.get("symbol"), request.get("timeframe")) != ("EURUSD", "M1") or not request.get("window_bars"):
        raise HTTPException(422, "Choose a frozen EURUSD M1 archive window")
    if cutoff not in market.get("replay_cutoffs", []):
        raise HTTPException(422, "Choose a captured session cutoff")
    peer = session["views"].get("comparison", {})
    if market.get("price_basis") != "BID" or not market.get("partitions"):
        raise HTTPException(409, "EURUSD requires pinned M1 BID candles")
    if peer.get("candles") and (peer.get("symbol"),peer.get("timeframe"),peer.get("price_basis"),peer.get("feed_id")) != (
            "GBPUSD","M1","BID",market.get("feed_id")):
        raise HTTPException(409, "Select GBPUSD M1 BID from the same feed for exact M15 context")
    # These are policy inputs from the frozen session. Alignment is always exact in London v1.
    rules=request.get("smt_rules") or {"period":3,"tolerance_bps":0.5,"confirmation_bars":1}
    try:
        return evaluate(market,peer,cutoff,rules,require_sweep)
    except ValueError as error:
        raise HTTPException(409,str(error)) from error


@app.get('/api/replay/sessions/{session_id}/london-range')
def london_range(session_id: str, first: date, last: date, cutoff: int, require_sweep: bool = False):
    from datetime import timedelta
    from .london_setup import LONDON, evaluate, session_window, decision_opens
    if not 0 <= (last-first).days < 31:
        raise HTTPException(422,"Select one to 31 London dates in order")
    session = replay_session(session_id)
    market, peer = session["market"], session["views"].get("comparison", {})
    if (market.get("symbol"), market.get("timeframe"), market.get("price_basis")) != ("EURUSD","M1","BID") or not market.get("partitions"):
        raise HTTPException(422,"Select a frozen EURUSD M1 BID archive")
    if cutoff not in market.get("replay_cutoffs",[]):
        raise HTTPException(422,"Select a captured cutoff")
    if peer.get("candles") and (peer.get("symbol"),peer.get("timeframe"),peer.get("price_basis"),peer.get("feed_id")) != ("GBPUSD","M1","BID",market["feed_id"]):
        raise HTTPException(409,"Comparison requires GBPUSD M1 BID from the same feed")
    rules=session["request"].get("smt_rules") or {"period":3,"tolerance_bps":0.5,"confirmation_bars":1}
    report={"session":session_id,"policy":"LONDON_CISD_V1","cutoff":cutoff,"require_sweep":require_sweep,"rules":rules,
            "primary_pins":market["partitions"],"peer_pins":peer.get("partitions",[]),"days":[]}
    for offset in range((last-first).days+1):
        day=first+timedelta(days=offset)
        start,end=session_window(int(datetime(day.year,day.month,day.day,12,tzinfo=LONDON).timestamp()))
        row={"date":day.isoformat(),"window":[start,end]}
        if end>cutoff:
            raise HTTPException(422,"The selected date range ends after the replay cutoff")
        if day.weekday()>=5:
            row["state"]="SCHEDULED_CLOSURE"
        else:
            required=set(range(start-60,end,60))
            eligible = decision_opens(start, end, end)
            missing={}
            for symbol,lane in (("EURUSD",market),("GBPUSD",peer)):
                observed={bar["time"] for bar in lane.get("candles",[]) if (bar.get("available_at") or bar["time"]+60)<=end}
                missing[symbol]=sorted(required-observed)
            result=evaluate(market,peer,end,rules,require_sweep)
            row.update(missing=missing,candidates=result["candidates"],execution=result["execution"])
            row["state"]=("MATCHED" if any(c["state"]=="MATCHED" for c in row["candidates"]) else
                          "UNAVAILABLE" if any(t in eligible for gaps in missing.values() for t in gaps) or any(c["state"]=="UNAVAILABLE" for c in row["candidates"]) else "NO_SETUP")
        report["days"].append(row)
    encoded=json.dumps(report,sort_keys=True,separators=(",",":"),allow_nan=False)
    return dict(report,report_id=sha256(encoded.encode()).hexdigest())


@app.get('/api/replay/sessions/{session_id}/higher-timeframe')
def replay_higher_timeframe(session_id: str, hour_start: int = Query(ge=0), cutoff: int = Query(ge=0),
                            view: str = Query(default="primary", pattern=r"^(primary|comparison|[234])$")):
    return inspect_hour(replay_session(session_id), view, hour_start, cutoff)


@app.get('/api/replay/sessions/{session_id}/structure-liquidity')
def replay_structure_liquidity(session_id: str, cutoff: int = Query(ge=0),
                               view: str = Query(default="primary", pattern=r"^(primary|comparison|[234])$"),
                               event_id: str | None = Query(default=None, pattern=r"^[a-f0-9]{64}$"),
                               before: int | None = Query(default=None, ge=0)):
    return inspect_structure_liquidity(replay_session(session_id), view, cutoff, event_id, before)


@app.get('/api/replay/sessions/{session_id}/crt')
def replay_crt(session_id: str, cutoff: int = Query(ge=0),
               view: str = Query(default="primary", pattern=r"^(primary|comparison|[234])$"),
               range_id: str | None = Query(default=None, pattern=r"^[a-f0-9]{64}$"),
               before: int | None = Query(default=None, ge=0)):
    return inspect_crt(replay_session(session_id), view, cutoff, range_id, before)


@app.get('/api/replay/sessions/{session_id}/confluence')
def replay_confluence(session_id: str, cutoff: int = Query(ge=0),
                      profile: Literal["CRT_SMT_M5_V1"] = "CRT_SMT_M5_V1",
                      receipt_id: str | None = Query(default=None, pattern=r"^[a-f0-9]{64}$")):
    return inspect_confluence(replay_session(session_id), cutoff, profile, receipt_id)


@app.get('/api/replay/sessions/{session_id}/confluence/receipts')
def saved_replay_confluence(session_id: str, cutoff: int = Query(ge=0),
                            profile: Literal["CRT_SMT_M5_V1"] = "CRT_SMT_M5_V1",
                            limit: int = Query(default=24, ge=1, le=48),
                            before_cutoff: int | None = Query(default=None, ge=0),
                            before_id: str | None = Query(default=None, pattern=r"^[a-f0-9]{64}$"),
                            selected_id: str | None = Query(default=None, pattern=r"^[a-f0-9]{64}$")):
    return list_pinned_confluence(replay_session(session_id), cutoff, profile, limit, before_cutoff, before_id, selected_id)


@app.post('/api/replay/sessions/{session_id}/confluence')
def pin_replay_confluence(session_id: str, cutoff: int = Query(ge=0),
                          receipt_id: str = Query(pattern=r"^[a-f0-9]{64}$"),
                          profile: Literal["CRT_SMT_M5_V1"] = "CRT_SMT_M5_V1"):
    return pin_confluence(replay_session(session_id), cutoff, profile, receipt_id)


@app.get('/api/replay/sessions/{session_id}/zones')
def replay_zones(session_id: str, cutoff: int = Query(ge=0),
                 view: str = Query(default="primary", pattern=r"^(primary|comparison|[234])$"),
                 mitigation: Literal["wick", "close"] = "wick",
                 zone_id: str | None = Query(default=None, pattern=r"^[a-f0-9]{64}$"),
                 before: int | None = Query(default=None, ge=0)):
    return inspect_zones(replay_session(session_id), view, cutoff, mitigation, zone_id, before)


@app.post('/api/replay/sessions/{session_id}/checkpoint')
def checkpoint_replay(session_id:str,checkpoint:ReplayCheckpoint):
    session=replay_session(session_id)
    market = session["market"]
    size = len(market.get("replay_cutoffs", market["candles"]))
    if checkpoint.position>=size or any(not 0<=index<size for index in checkpoint.bookmarks):
        raise HTTPException(422,"Replay position or bookmark is outside the frozen snapshot")
    selected = checkpoint.selected
    if selected is not None:
        if selection_available_at(session, selected.view, selected.time) is None:
            raise HTTPException(422, "Selected candle is outside its frozen replay pane")
    result = {"position": checkpoint.position, "bookmarks": sorted(set(checkpoint.bookmarks))}
    with transaction() as db:
        db.execute("""INSERT INTO replay_checkpoints VALUES(?,?,?,?) ON CONFLICT(session_id) DO UPDATE
                      SET position=excluded.position,bookmarks=excluded.bookmarks,updated_at=excluded.updated_at""",
                   (session_id,checkpoint.position,json.dumps(result["bookmarks"]),utc_now()))
        if selected:
            db.execute("""INSERT INTO replay_selections VALUES(?,?,?) ON CONFLICT(session_id) DO UPDATE
                          SET view=excluded.view,candle_time=excluded.candle_time""",(session_id,selected.view,selected.time))
        elif "selected" in checkpoint.model_fields_set:
            db.execute("DELETE FROM replay_selections WHERE session_id=?", (session_id,))
        selection = db.execute("SELECT view,candle_time AS time FROM replay_selections WHERE session_id=?", (session_id,)).fetchone()
        if selection:
            available = selection_available_at(session, selection["view"], selection["time"])
            if available is not None and available <= checkpoint_cutoff(market, checkpoint.position):
                result["selected"] = dict(selection)
            else:
                db.execute("DELETE FROM replay_selections WHERE session_id=?", (session_id,))
    return result
