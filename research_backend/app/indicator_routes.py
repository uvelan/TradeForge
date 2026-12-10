import asyncio
import json
import logging
from bisect import bisect_left
from hashlib import sha256
from time import time_ns
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .indicators import Bar, REGISTRY, calculate
from .indicator_engine import Evaluation, IndicatorSpec, Window, catalog, evaluate, range_series
from .indicator_history import load_reference
from .structure_pages import StaleStructureCursor
from .market import FRAME_MIN, symbol_currencies, mt5_live_feed_id, mt5_rates
from .mt5_session_clock import SESSION_ZONES, broker_wall_label, live_session_candles
from .smt import AutoRelationship, automatic_relationship, confirmation_timing, daily_pair_inputs, detect_smt, forex_daily_closed, mt5_daily_closed, mt5_weekend_closed, paired_runs
from .smt_causal import StrictSmtRequest, evaluate_strict_smt
from .analysis_evidence import ResourceLimit
from .db import one, rows, transaction
from .smt_capture import verified_capture
from .smt_clock import historical_payload, evidence_time_sql, chronological_time, project_clock
from .smt_history import event_identity, record_smt, scope_key
from . import archive_smt_watch as archive_watch
from .smt_history import WatchLeaseLost
from .smt_monitor_lease import MonitorLease, claim, finish
from .storage import read_partition
from .saved_history import saved_range

router = APIRouter(prefix="/api/indicators")


@router.post("/smt/strict")
def strict_smt(request: StrictSmtRequest):
    try:
        return evaluate_strict_smt(request)
    except StaleStructureCursor as error:
        raise HTTPException(409, str(error)) from error
    except ResourceLimit as error:
        raise HTTPException(422, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


class ChartCalculation(BaseModel):
    source: str = Field(max_length=40)
    timeframe: str = Field(max_length=10)
    candles: list[Bar] = Field(max_length=2000)


class Calculation(ChartCalculation):
    indicator: str
    period: int = Field(ge=2, le=200)


class BrokerSessionCalculation(ChartCalculation):
    source: Literal["MT5"]
    feed_id: str = Field(max_length=200)
    indicator: Literal["session_asia", "session_london", "session_new_york"]
    session: Window


class SmtFeed(BaseModel):
    forex_currencies: tuple[str, str] | None = None
    is_forex: bool | None = None
    source: Literal["MT5", "MT5_SAVED", "DUKASCOPY_SAVED", "DEMO", "BINANCE_SPOT"]
    symbol: str = Field(min_length=1, max_length=64)
    feed_id: str = Field(min_length=1, max_length=200)
    price_basis: str = Field(min_length=1, max_length=100)
    dataset_id: str | None = Field(default=None, max_length=100)
    archive_range: tuple[int, int] | None = None
    partitions: list[dict[str, str]] = Field(default_factory=list, max_length=50)


class SmtParameters(BaseModel):
    relationship: Literal["POSITIVE", "INVERSE"] | None = Field(default=None, exclude_if=lambda value: value is None)
    period: int = Field(default=3, ge=2, le=20)
    alignment_bars: int = Field(default=2, ge=0, le=10)
    tolerance_bps: float = Field(default=0.5, ge=0, le=100, allow_inf_nan=False)
    confirmation_bars: int = Field(default=1, ge=0, le=20)


class SmtRules(SmtParameters):
    timeframe: str


class SmtCalculation(SmtRules):
    primary: list[Bar] = Field(max_length=2000)
    comparison: list[Bar] = Field(max_length=2000)
    primary_feed: SmtFeed | None = None
    comparison_feed: SmtFeed | None = None
    replay: bool = False
    alert_after: int | None = Field(default=None, ge=0)


class LiveSmtWatch(SmtRules):
    primary_symbol: str = Field(min_length=1, max_length=64)
    comparison_symbol: str = Field(min_length=1, max_length=64)
    enabled: bool = True


class LiveSmtCalculation(LiveSmtWatch):
    primary_chart_start: int | None = Field(default=None, ge=0)
    comparison_chart_start: int | None = Field(default=None, ge=0)
    available_through: int = Field(ge=0)
    alert_after: int | None = Field(default=None, ge=0)


def response_for(events: list[dict], alerts: list[dict], rules: dict, step: int, authority: str, automatic: AutoRelationship, provenance=None, observed=None):
    for event in events + alerts:
        event["timing"] = confirmation_timing(event, rules)
        event["available_at"] = event["confirmed_at"]
        event["confirmation_bar_time"] = event["confirmed_at"] - step if event["confirmed_at"] is not None else None
        project_clock(event, provenance, observed)
    return {"version": 2, "rules": rules, "events": events, "alerts": alerts, "authority": authority,
            "comparison_relationship": {"effective": rules.get("relationship", "POSITIVE"),
                                        "automatic": automatic.value, "reason": automatic.reason}}


def rule_parameters(request: SmtRules, automatic="POSITIVE") -> dict:
    rules = request.model_dump(include={"period", "alignment_bars", "tolerance_bps", "confirmation_bars"})
    relationship = request.relationship or automatic
    # Keep existing positive journal and watch keys stable.
    if relationship == "INVERSE":
        rules["relationship"] = relationship
    return rules


def validate_watch(request: LiveSmtWatch):
    if request.timeframe not in FRAME_MIN or request.primary_symbol.casefold() == request.comparison_symbol.casefold():
        raise HTTPException(422, "Use a supported timeframe and two different MT5 instruments")


@router.post("/smt/live")
def live_smt(request: LiveSmtCalculation):
    return capture_live_smt(request)


def smt_calendar(timeframe, left, right):
    if timeframe not in FRAME_MIN or not left or not right or left["feed_id"] != right["feed_id"]:
        return None
    sources = {"MT5", "MT5_SAVED"} if timeframe == "D1" else {"MT5"}
    for feed in (left, right):
        if feed["source"] not in sources:
            return None
        # Saved instruments are verified by their archived identity. A client
        # classification may only describe a live or replayed MT5 capture.
        forex = feed.get("is_forex") if feed["source"] == "MT5" else None
        if forex is None:
            forex = symbol_currencies(feed["symbol"])
        if not forex:
            return None
    if timeframe != "D1":
        return mt5_weekend_closed
    server = "mt5:MetaQuotes-Demo"
    archived_server = "mt5-" + sha256(server.encode()).hexdigest()[:12]
    return mt5_daily_closed if left["feed_id"] in {server, archived_server} else forex_daily_closed


def live_smt_coverage(primary, comparison, step, cutoff, closed=None):
    left, right = ({bar.time: bar for bar in lane} for lane in (primary, comparison))
    runs = list(paired_runs(left, right, step, closed))
    suffix = runs[-1] if runs else []
    tails = [lane[-1].time if lane else None for lane in (primary, comparison)]
    through = suffix[-1] + step if suffix else None
    if (not suffix or tails != [suffix[-1], suffix[-1]]
            or any(not closed or not closed(slot) for slot in range(through, cutoff-step+1, step))):
        return [], [], {"status": "DEGRADED", "reason": "PAIRED_TAIL_UNAVAILABLE",
                        "paired_closed_through": through}

    common_start = max(primary[0].time, comparison[0].time)
    gap = (len(runs) > 1 or any(time >= common_start and time not in right for time in left)
           or any(time >= common_start and time not in left for time in right))
    return [left[time] for time in suffix], [right[time] for time in suffix], {
        "status": "DEGRADED" if gap else "CONTIGUOUS",
        "reason": "PAIRED_HISTORY_GAP" if gap else None,
        "paired_contiguous_from": suffix[0], "paired_closed_through": through,
    }


def capture_live_smt(request: LiveSmtCalculation, monitor_lease: MonitorLease | None = None):
    validate_watch(request)
    step = FRAME_MIN[request.timeframe] * 60
    now = int(datetime.now(UTC).timestamp())
    try:
        feed_id = mt5_live_feed_id()
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error
    # Chart bounds are native MT5 labels. The background poll supplies a UTC instant.
    if monitor_lease:
        cutoff = broker_wall_label(min(now, request.available_through), feed_id)
    else:
        cutoff = min(broker_wall_label(now, feed_id), request.available_through)

    prior = archive_watch.checkpoint(monitor_lease.generation) if monitor_lease else {}
    frontier = prior.get("verified_through")
    catch_up = frontier is not None and cutoff-frontier > 500*step
    def capture(symbol, chart_start, limit):
        metadata = {}
        kwargs = {}
        if catch_up:
            kwargs["window"] = (frontier-80*step,frontier+500*step)
        else:
            kwargs["last_open"] = max(0, cutoff - step)
        values = mt5_rates(symbol, request.timeframe, limit, include_latest=True, provenance=metadata, **kwargs)
        candles = [Bar.model_validate(bar) for bar in values if bar["time"] + step <= cutoff]
        if not metadata.get("feed_id") or metadata.get("price_basis") not in {"BID", "LAST_TRADE"}:
            raise ValueError("MT5 feed or basis unavailable")
        if metadata["feed_id"] != feed_id:
            raise ValueError("MT5 broker changed during SMT capture")
        if (not candles and not monitor_lease) or any(a.time >= b.time for a, b in zip(candles, candles[1:])):
            raise ValueError("MT5 returned no closed candles or unordered candles")
        prefix = []
        if chart_start is not None:
            earlier = [bar for bar in values if bar["time"] < chart_start and bar["time"] + step <= cutoff]
            prefix = live_session_candles(earlier, request.timeframe, metadata)["candles"]
        return candles, {"symbol": symbol, "source": "MT5", **metadata}, prefix

    try:
        primary_limit = comparison_limit = 600
        while True:
            primary, left, primary_prefix = capture(request.primary_symbol, request.primary_chart_start, primary_limit)
            comparison, right, comparison_prefix = capture(request.comparison_symbol, request.comparison_chart_start, comparison_limit)
            if (left["feed_id"], left["price_basis"]) != (right["feed_id"], right["price_basis"]):
                raise ValueError("MT5 feeds or price bases do not match")
            calendar = smt_calendar(request.timeframe, left, right)
            eligible_left, eligible_right, closed = daily_pair_inputs(primary, comparison, calendar)
            # Read one older actual bar for each discarded holiday on a full leg.
            # Keep ordinary unmatched weekdays in the inputs for gap detection.
            add_left = max(0, 600 - len(eligible_left)) if len(primary) == primary_limit else 0
            add_right = max(0, 600 - len(eligible_right)) if len(comparison) == comparison_limit else 0
            if catch_up or not (add_left or add_right):
                break
            primary_limit += add_left
            comparison_limit += add_right
    except (RuntimeError, ValueError) as error:
        raise HTTPException(503, str(error)) from error
    automatic = automatic_relationship(left, right)
    rules = rule_parameters(request, automatic.value)
    # Keep contract discovery metadata out of durable watch and journal identities.
    for feed in (left, right):
        feed.pop("is_forex", None)
        feed.pop("forex_currencies", None)
    provenance = {"timeframe": request.timeframe, "primary": left, "comparison": right,
                  "authority": "VERIFIED_MT5_CAPTURE"}
    paired_primary, paired_comparison, coverage = live_smt_coverage(
        eligible_left[-600:], eligible_right[-600:], step, cutoff, closed)
    progress = None
    if monitor_lease:
        valid_scopes = {scope_key(provenance, rules)}
        if request.relationship is None and rules.get("relationship") == "INVERSE":
            # The old default used identical source observations under a positive scope.
            valid_scopes.add(scope_key(provenance, {k: v for k, v in rules.items() if k != "relationship"}))
        if prior.get("scope") and prior["scope"] not in valid_scopes:
            raise HTTPException(409,"Watch feed identity changed. Configure a new watch.")
        lanes = {}
        for side,fetched in (("primary",primary),("comparison",comparison)):
            known = {b["time"]:Bar.model_validate(b) for b in prior.get("observations",{}).get(side,[])}
            known.update({b.time:b for b in fetched})
            lanes[side] = known
        observations = lanes
        if calendar in (mt5_daily_closed, forex_daily_closed):
            watch_left, watch_right, closed = daily_pair_inputs(
                list(lanes["primary"].values()), list(lanes["comparison"].values()), calendar)
            lanes = {"primary": {b.time: b for b in watch_left}, "comparison": {b.time: b for b in watch_right}}
        # On enrollment the paired contiguous history before the first shared
        # gap is unknown. Bootstrap from the most recent complete segment,
        # then require every subsequent slot from that durable frontier.
        initial = max((min(v) for v in lanes.values() if v), default=cutoff//step*step)
        if frontier is None and all(lanes.values()):
            enrolled = broker_wall_label(monitor_lease.generation//1_000_000_000, feed_id)
            left_prefix, right_prefix = ({t: bar for t, bar in lane.items() if t+step <= enrolled}
                                         for lane in lanes.values())
            for run in paired_runs(left_prefix, right_prefix, step, closed):
                initial = run[0]
        start = frontier if frontier is not None else prior.get("waiting_from",initial)
        through = start
        until = min(cutoff//step*step,start+500*step)
        while through < until:
            observed = [through in lane for lane in lanes.values()]
            if not (all(observed) or (closed and closed(through) and not any(observed))):
                break
            through+=step
        missing = [side for side,v in lanes.items() if through not in v] if through<until else []
        prefix = sorted(set(lanes["primary"]) & set(lanes["comparison"]))
        eligible = [t for t in prefix if t<through]
        if frontier is None:
            eligible = [t for t in eligible if t>=start]
        else:
            eligible = [t for t in eligible if t>=prior.get("history_start",start)]
        # Retain the previous verified prefix across a sparse poll; no new bar can cross the first missing slot.
        paired_primary,paired_comparison = ([lanes[k][t] for t in eligible] for k in ("primary","comparison"))
        coverage = {**coverage,"status":"DEGRADED" if missing else coverage["status"],
                    "reason":"PAIRED_HISTORY_GAP" if missing else coverage["reason"],"paired_closed_through":through}
        progress = {"scope":scope_key(provenance,rules),"last_poll_at":now,"coverage":coverage,
                    "verified_through": through if eligible else frontier,
                    "waiting_from":through,"history_start":eligible[0] if eligible else start,
                    "status":"DEGRADED" if coverage["status"]=="DEGRADED" else "WATCHING",
                    "gap":{"open_time":through,"symbols":[provenance[k]["symbol"] for k in missing]} if missing else None,
                    "observations":{k:[v[t].model_dump() for t in sorted(v) if through-600*step<=t<through+500*step]
                                    for k,v in observations.items()}}
    coverage["paired_candle_count"] = len(paired_primary)
    events = detect_smt(paired_primary, paired_comparison, **rules, step=step, closed=closed)
    bar_times = {side: [bar.time for bar in bars] for side, bars in (("primary", paired_primary), ("comparison", paired_comparison))}
    for event in events:
        capture_evidence = {}
        for side, bars in (("primary", paired_primary), ("comparison", paired_comparison)):
            pivot = bisect_left(bar_times[side], event[side]["previous"]["time"])
            evidence = [bar.model_dump() for bar in bars[max(0, pivot-rules["period"]):]]
            capture_evidence[side] = evidence
        event["capture"] = capture_evidence
    alert_after = request.alert_after if monitor_lease else max(request.alert_after, now - step * 2) if request.alert_after is not None else None
    if alert_after is not None:
        alert_after = broker_wall_label(alert_after, feed_id)
    scope = scope_key(provenance, rules)
    observed = int(datetime.now(UTC).timestamp())
    alerts, corrected = record_smt(
        events, scope, provenance, rules, alert_after=alert_after, capture_step=step,
        capture={"primary": [bar.model_dump() for bar in primary],
                 "comparison": [bar.model_dump() for bar in comparison]}, observed_at=observed,
        monitor_lease=monitor_lease, progress=progress,
    )
    events = [event for event in events if event["id"] not in corrected]
    for event in events:
        event["event_key"] = event_identity(scope,event)
    for event in events + alerts:
        event.pop("capture", None)
    return {**response_for(events, alerts, rules, step, provenance["authority"], automatic, provenance, observed),
            "scope": scope, "corrected_ids": sorted(corrected), "coverage": coverage,
            "chart_prefix": {"primary": primary_prefix, "comparison": comparison_prefix}}


MONITOR_INTERVAL_SECONDS = 5


def monitor_configuration() -> dict | None:
    row = one("SELECT configuration, enabled_at FROM smt_monitor WHERE id=1")
    return {**json.loads(row["configuration"]), "enabled_at": row["enabled_at"]} if row else None


@router.get("/smt/monitor")
def monitor_status(request: Request):
    configuration = monitor_configuration()
    state = request.app.state.smt_monitor
    installed = {**configuration, "enabled_at": configuration["enabled_at"] // 1_000_000_000} if configuration else None
    if configuration is None:
        return {"configuration": None}
    progress = archive_watch.checkpoint(configuration["enabled_at"])
    progress.pop("observations",None)
    result = {**(state["result"] if state.get("configuration")==configuration else {}), **progress}
    scope = result.get("scope")
    alert = next(iter(active_alerts(1, scope)), None) if scope else None
    correction = one("SELECT payload FROM smt_source_corrections WHERE scope_key=? ORDER BY event_time DESC, event_key LIMIT 1",
                     (scope,)) if scope else None
    return {"configuration": installed, **result, "latest_alert": alert,
            "latest_correction": project_clock(json.loads(correction["payload"])) if correction else None}


@router.post("/smt/monitor/archive")
def configure_archive_watch(watch:archive_watch.ArchiveWatch):
    try:
        feeds,_ = archive_watch.inputs(watch)
    except (ValueError,RuntimeError,OSError) as error:
        raise HTTPException(409,str(error)) from error
    config = dict(archive=watch.model_dump(),primary_symbol=feeds["primary"].symbol,
                  comparison_symbol=feeds["comparison"].symbol,timeframe="M5",enabled=True,
                  **rule_parameters(SmtRules(timeframe="M5",**watch.model_dump())))
    with transaction() as db:
        db.execute("""INSERT INTO smt_monitor VALUES(1,?,?) ON CONFLICT(id) DO UPDATE
            SET configuration=excluded.configuration,enabled_at=excluded.enabled_at
            WHERE smt_monitor.configuration!=excluded.configuration""",(json.dumps(config,sort_keys=True),time_ns()))
    return config


@router.post("/smt/monitor")
def configure_monitor(watch: LiveSmtWatch):
    validate_watch(watch)
    with transaction() as db:
        if watch.enabled:
            db.execute(
                """INSERT INTO smt_monitor VALUES(1, ?, ?) ON CONFLICT(id) DO UPDATE
                   SET configuration=excluded.configuration, enabled_at=excluded.enabled_at
                   WHERE smt_monitor.configuration != excluded.configuration""",
                (watch.model_dump_json(), time_ns()),
            )
        else:
            db.execute("DELETE FROM smt_monitor WHERE id=1")
    return {"enabled": watch.enabled}


def active_alerts(limit: int, scope: str | None = None):
    query = """SELECT payload FROM smt_alerts AS alerts WHERE NOT EXISTS (
                   SELECT 1 FROM smt_source_corrections AS correction WHERE correction.event_key=alerts.event_key
               ) AND NOT EXISTS (
                   SELECT 1 FROM smt_event_history AS history
                   WHERE history.event_key=alerts.event_key AND history.status='SMT_INVALIDATED'
               )"""
    args = (limit,)
    if scope is None:
        query += " AND COALESCE(json_extract(alerts.payload,'$.provenance.authority'),'')!='HISTORICAL_SIMULATION'"
    if scope is not None:
        query += " AND scope_key=?"
        args = (scope, limit)
    clock = chronological_time("alerts.event_time", "alerts.payload")
    return [project_clock(json.loads(row["payload"])) for row in rows(query + f" ORDER BY {clock} DESC, event_key LIMIT ?", args)]


@router.get("/smt/alerts")
def smt_alerts(limit: int = Query(25, ge=1, le=100)):
    return active_alerts(limit)


def poll_monitor(state: dict):
    configuration = monitor_configuration()
    if configuration is None:
        return
    token = configuration["enabled_at"]
    lease = claim(token)
    if lease is None:
        return
    now = int(datetime.now(UTC).timestamp())
    try:
        if "archive" in configuration:
            result = archive_watch.advance(archive_watch.ArchiveWatch.model_validate(configuration["archive"]),lease)
        else:
            capture = LiveSmtCalculation(**{**configuration, "available_through": now,
                                           "alert_after": token // 1_000_000_000})
            response = capture_live_smt(capture, monitor_lease=lease)
            result = {"last_poll_at": now, "error": None, "scope": response["scope"], "coverage": response["coverage"]}
    except WatchLeaseLost:
        return
    except (RuntimeError,ValueError,OSError) as error:
        result = {"last_poll_at":now,"error":str(error)}
    except HTTPException as error:
        result = {"last_poll_at": now, "error": str(error.detail)}
    finally:
        current = finish(lease)
    if current:
        state.update(configuration=configuration, result=result)


async def run_smt_monitor(stop: asyncio.Event, state: dict):
    while not stop.is_set():
        try:
            await asyncio.to_thread(poll_monitor, state)
        except Exception:
            logging.getLogger(__name__).exception("SMT monitor poll failed")
        try:
            await asyncio.wait_for(stop.wait(), MONITOR_INTERVAL_SECONDS)
        except TimeoutError:
            continue


def resolve_saved_feed(feed: SmtFeed, timeframe: str, supplied: list[Bar], step: int) -> tuple[list[Bar], dict]:
    if feed.archive_range is not None:
        try:
            archive = saved_range(feed.source.removesuffix("_SAVED"), feed.symbol, timeframe, *feed.archive_range, step, 2000)
            if (archive["feed_id"] != feed.feed_id or archive["price_basis"] != feed.price_basis
                    or archive["partitions"] != feed.partitions):
                raise ValueError("Archive partition lineage changed")
            canonical = [Bar.model_validate(bar) for bar in archive["candles"]]
            window = [bar for bar in canonical if supplied[0].time <= bar.time <= supplied[-1].time]
            if window != supplied:
                raise ValueError("Chart candles differ from archive")
        except (ValueError, OSError, RuntimeError) as error:
            raise HTTPException(409, f"SOURCE_MISMATCH: {error}") from error
        return window, {**feed.model_dump(exclude={"is_forex", "forex_currencies"}), "coverage": archive["coverage"]}
    dataset = one("SELECT * FROM datasets WHERE id = ?", (feed.dataset_id,))
    if (not dataset or dataset["kind"] != "candles" or dataset["timeframe"] != timeframe
            or dataset["provider"] + "_SAVED" != feed.source or dataset["symbol"] != feed.symbol
            or dataset["feed_id"] != feed.feed_id or dataset["price_basis"] != feed.price_basis):
        raise HTTPException(409, "SOURCE_MISMATCH: saved dataset metadata differs")
    try:
        canonical = [Bar.model_validate(bar) for bar in read_partition(dataset, max_rows=2000)]
    except (ValueError, OSError, RuntimeError) as error:
        raise HTTPException(409, "SOURCE_MISMATCH: saved dataset failed verification") from error
    clock = int(datetime.now(UTC).timestamp())
    if (not canonical or any(bar.time % step or bar.time + step > clock for bar in canonical)
            or any(a.time >= b.time for a, b in zip(canonical, canonical[1:]))):
        raise HTTPException(409, "SOURCE_MISMATCH: saved candles must be aligned, closed and ordered")
    if not supplied:
        return [], {}
    window = [bar for bar in canonical if supplied[0].time <= bar.time <= supplied[-1].time]
    if window != supplied:
        raise HTTPException(409, "SOURCE_MISMATCH: chart candles differ from the saved dataset")
    coverage = "GAPPED" if any(b.time - a.time != step for a, b in zip(canonical, canonical[1:])) else "CONTIGUOUS"
    return window, {**feed.model_dump(exclude={"is_forex", "forex_currencies"}), "sha256": dataset["sha256"], "coverage": coverage}


@router.post("/smt")
def smt(request: SmtCalculation):
    if request.timeframe not in FRAME_MIN:
        raise HTTPException(422, "Unsupported timeframe")
    for series in (request.primary, request.comparison):
        if any(left.time >= right.time for left, right in zip(series, series[1:])):
            raise HTTPException(422, "Candle times must be strictly increasing")
    step = FRAME_MIN[request.timeframe] * 60
    alerts = []
    first, second = request.primary_feed, request.comparison_feed
    left_feed = first.model_dump() if first else None
    right_feed = second.model_dump() if second else None
    automatic = automatic_relationship(left_feed, right_feed)
    rules = rule_parameters(request, automatic.value)
    if first and second and (first.source != second.source or first.feed_id != second.feed_id
                             or first.price_basis != second.price_basis
                             or "UNSPECIFIED" in first.price_basis.upper()
                             or first.symbol.casefold() == second.symbol.casefold()):
        raise HTTPException(422, "SMT requires distinct instruments with matching feed and price basis")
    primary, comparison = request.primary, request.comparison
    provenance = None
    if first and second and first.source in {"MT5_SAVED", "DUKASCOPY_SAVED"} and primary and comparison:
        primary, left = resolve_saved_feed(first, request.timeframe, primary, step)
        comparison, right = resolve_saved_feed(second, request.timeframe, comparison, step)
        provenance = {"timeframe": request.timeframe, "primary": left, "comparison": right,
                      "authority": "VERIFIED_SAVED_DATASET"}
    closed = smt_calendar(request.timeframe, left_feed, right_feed)
    events = detect_smt(primary, comparison, **rules, step=step, closed=closed)
    if provenance and events and not request.replay:
        scope = scope_key(provenance, rules)
        record_smt(events, scope, provenance, rules)
        for event in events:
            event["event_key"] = event_identity(scope,event)
    return response_for(events, alerts, rules, step, "VERIFIED_SAVED_DATASET" if provenance else "CLIENT_SUPPLIED_UNVERIFIED", automatic)


@router.get("/smt/history")
def smt_history(limit: int = Query(100, ge=1, le=500)):
    events = [json.loads(row["payload"]) for row in rows(
        f"""SELECT payload FROM (
            SELECT payload, {chronological_time("event_time", "payload")} AS event_time, event_key, status FROM smt_event_history
            UNION ALL
            SELECT payload, event_time, event_key, 'SMT_SOURCE_CORRECTED' FROM smt_source_corrections
        ) ORDER BY event_time DESC, event_key, status LIMIT ?""", (limit,)
    )]
    for event in events:
        event["authority"] = event.get("provenance", {}).get("authority", "CLIENT_SUPPLIED_UNVERIFIED")
        event["timing"] = confirmation_timing(event, event["rules"])
        event["available_at"] = event["confirmed_at"]
        project_clock(event)
    return events


@router.get("/signals")
def signals(q: str = Query("", max_length=128), direction: Literal["bullish", "bearish"] | None = None,
            status: Literal["SMT_CANDIDATE", "SMT_CONFIRMED", "SMT_INVALIDATED", "SMT_SOURCE_CORRECTED"] | None = None,
            timeframe: str | None = Query(None, max_length=10), source: str | None = Query(None, max_length=30),
            instrument: str | None = Query(None, max_length=64), start: int | None = Query(None, ge=0),
            end: int | None = Query(None, ge=0), as_of: int | None = Query(None,ge=0), cursor: str | None = Query(None, max_length=90),
            sort: Literal["newest", "oldest"] = "newest", limit: int = Query(25, ge=1, le=100), event_key: str | None = Query(None, pattern=r"^[0-9a-f]{64}$")):
    if start is not None and end is not None and start >= end:
        raise HTTPException(422, "Choose an end time after the start")
    conditions, parameters = [], []
    for sql, value in (
        ("event_key=?", event_key), ("status=?", status), ("json_extract(payload,'$.direction')=?", direction),
        ("json_extract(payload,'$.provenance.timeframe')=?", timeframe),
        ("json_extract(payload,'$.provenance.primary.source')=?", source),
        ("event_time>=?", start), ("event_time<?", end),
    ):
        if value is not None:
            conditions.append(sql)
            parameters.append(value)
    if instrument:
        conditions.append("""lower(?) IN (lower(json_extract(payload,'$.provenance.primary.symbol')),
                                          lower(json_extract(payload,'$.provenance.comparison.symbol')))""")
        parameters.append(instrument)
    if q:
        conditions.append("""(instr(lower(event_key), lower(?)) OR instr(lower(json_extract(payload,'$.id')), lower(?))
            OR instr(lower(json_extract(payload,'$.provenance')), lower(?))
            OR EXISTS (SELECT 1 FROM plan_versions AS plan
                       WHERE json_extract(plan.payload,'$.signal_reference.event_key')=latest.event_key
                         AND instr(lower(plan.trade_id), lower(?))))""")
        parameters.extend([q] * 4)
    page_filter = ""
    if cursor is not None:
        timestamp, _, key = cursor.partition(":")
        if not timestamp.isascii() or not timestamp.isdecimal() or int(timestamp) >= 2**63 or len(key) != 64 or any(char not in "0123456789abcdef" for char in key):
            raise HTTPException(422, "Invalid signal cursor")
        comparison = "<" if sort == "newest" else ">"
        page_filter = f" WHERE (event_time {comparison} ? OR (event_time = ? AND event_key > ?))"
        parameters.extend([int(timestamp), int(timestamp), key])
    where = " AND " + " AND ".join(conditions) if conditions else ""
    page = rows(f"""
        WITH history AS (
            SELECT event_key,{chronological_time("event_time", "payload", market_only=True)} AS event_time,status,{historical_payload("h")} AS payload,
                CASE status WHEN 'SMT_INVALIDATED' THEN 3 WHEN 'SMT_CONFIRMED' THEN 2 ELSE 1 END AS priority
            FROM smt_event_history h
            UNION ALL
            SELECT event_key,event_time,'SMT_SOURCE_CORRECTED',payload,4 FROM smt_source_corrections
        ), latest AS (
            SELECT *, row_number() OVER(PARTITION BY event_key ORDER BY priority DESC) AS position FROM history WHERE (? IS NULL OR {evidence_time_sql()}<=?)
        )
        , matched AS (
            SELECT event_key,COALESCE(event_time,0) AS event_time,json_remove(payload,'$.capture') AS payload
            FROM latest WHERE position=1
        """ + where + "), page AS (SELECT * FROM matched" + page_filter + " ORDER BY event_time " +
        ("DESC" if sort == "newest" else "ASC") + ",event_key LIMIT ?) SELECT page.*, counts.total FROM (SELECT count(*) AS total FROM matched) counts LEFT JOIN page ON 1 ORDER BY page.event_time " + ("DESC" if sort == "newest" else "ASC") + ",page.event_key", (as_of,as_of,*parameters, limit + 1))
    total = page[0]["total"]
    results = []
    for row in page[:limit]:
        if row["event_key"] is None:
            continue
        event = json.loads(row["payload"])
        event.pop("capture", None)
        results.append(project_clock(event))
    last = page[limit-1] if len(page) > limit else None
    return {"items": results, "total": total, "next_cursor": f"{last['event_time']}:{last['event_key']}" if last else None}


@router.get("/signals/{event_key}")
def signal_revision(event_key: str, status: Literal["SMT_CANDIDATE", "SMT_CONFIRMED",
                    "SMT_INVALIDATED", "SMT_SOURCE_CORRECTED"]):
    if status == "SMT_SOURCE_CORRECTED":
        row = one("SELECT payload FROM smt_source_corrections WHERE event_key=?", (event_key,))
    else:
        row = one(f"SELECT {historical_payload('h')} AS payload FROM smt_event_history h WHERE event_key=? AND status=?", (event_key, status))
    if not row:
        raise HTTPException(404, "Signal revision unavailable")
    event = json.loads(row["payload"])
    event.pop("capture", None)
    return project_clock(event)


@router.get("/signals/{event_key}/plans")
def signal_plans(event_key: str):
    return rows("""SELECT version.trade_id,version.version,version.created_at,
                          json_extract(version.payload,'$.signal_reference.status') AS evidence_status,
                          json_extract(version.payload,'$.strategy') AS strategy, json_extract(version.payload,'$.symbol') AS symbol
                   FROM plan_versions AS version
                   WHERE json_extract(version.payload,'$.signal_reference.event_key')=?
                   ORDER BY version.created_at DESC,version.id LIMIT 100""",(event_key,))


@router.get("/signals/{event_key}/candles")
def signal_candles(event_key: str, status: Literal["SMT_CANDIDATE", "SMT_CONFIRMED",
                   "SMT_INVALIDATED", "SMT_SOURCE_CORRECTED"],
                   view: Literal["transition", "retrospective"] = "transition"):
    if status == "SMT_SOURCE_CORRECTED":
        correction = one("SELECT payload FROM smt_source_corrections WHERE event_key=?", (event_key,))
        if not correction:
            raise HTTPException(404, "Correction unavailable")
        event = json.loads(correction["payload"])
        if event["provenance"].get("authority") != "VERIFIED_MT5_CAPTURE":
            return signal_candles(event_key, event["source_correction"]["previous_status"], view)
    else:
        row = one(f"SELECT {historical_payload('h')} AS payload FROM smt_event_history h WHERE event_key=? AND status=?", (event_key, status))
        if not row:
            raise HTTPException(404, "Signal evidence unavailable")
        event = json.loads(row["payload"])
    provenance = event["provenance"]
    timeframe = provenance["timeframe"]
    step = FRAME_MIN[timeframe] * 60
    if "capture" in event or provenance.get("authority") == "VERIFIED_MT5_CAPTURE":
        captures = verified_capture(event)
        return {side: captures[side]["bars"] for side in ("primary", "comparison")}
    result = {}
    try:
        for side in ("primary", "comparison"):
            feed = provenance[side]
            if feed.get("archive_range"):
                archive = saved_range(feed["source"].removesuffix("_SAVED"), feed["symbol"], timeframe,
                                      *feed["archive_range"], step, 2000)
                if archive["partitions"] != feed["partitions"] or archive["coverage"]["truncated"]:
                    raise ValueError("Original partition selection unavailable")
                values = archive["candles"]
            else:
                dataset = one("SELECT * FROM datasets WHERE id=?", (feed["dataset_id"],))
                if not dataset or dataset["sha256"] != feed["sha256"] or dataset["rows_count"] > 2000:
                    raise ValueError("Original partition unavailable")
                values = read_partition(dataset)
            result[side] = [Bar.model_validate(bar).model_dump() for bar in values
                            if provenance.get("watch_start",0)<=bar["time"]<provenance.get("watch_end",float("inf"))
                            and (view == "retrospective" or bar["time"] + step <= event["transitions"][-1]["time"])]
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        raise HTTPException(409, f"Recorded evidence unavailable: {error}") from error
    return result


@router.get("")
def definitions():
    return catalog()


@router.post("/evaluate")
def evaluate_indicators(request: Evaluation):
    try:
        return evaluate(request, load_reference)
    except StaleStructureCursor as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.post("/calculate")
def indicator(request: Calculation | BrokerSessionCalculation):
    if any(left.time >= right.time for left, right in zip(request.candles, request.candles[1:])):
        raise HTTPException(422, "Candle times must be strictly increasing")
    try:
        if isinstance(request, BrokerSessionCalculation):
            minutes = FRAME_MIN.get(request.timeframe)
            if minutes is None or minutes >= 1440:
                raise ValueError("Session ranges require an intraday timeframe")
            step = minutes * 60
            if any(b.time < a.time + step for a, b in zip(request.candles, request.candles[1:])):
                raise ValueError("Session candles cannot overlap")
            if any(bar.time + step > 32_503_680_000 for bar in request.candles):
                raise ValueError("Unsupported candle time")
            spec = IndicatorSpec(id=request.indicator, session=request.session)
            zone = SESSION_ZONES.get(request.feed_id)
            if zone is None:
                raise ValueError("Broker session timezone unavailable")
            rows = [(bar, bar.time + step) for bar in request.candles]
            series, _ = range_series(rows, step, spec.id, spec, rows[-1][1] if rows else 0, broker_zone=zone)
            result = {"id": spec.id, "render": "overlay", "warmup_bars": None, "series": {
                name: [{"time": p["time"], "value": p["value"], "developing": p["status"] == "provisional"}
                       for p in points] for name, points in series.items()}}
        else:
            if request.indicator not in REGISTRY:
                raise ValueError("Unknown indicator")
            result = calculate(request.candles, request.indicator, request.period)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {**result,
            "source": request.source, "timeframe": request.timeframe, "authority": "CLIENT_SUPPLIED_UNVERIFIED"}
