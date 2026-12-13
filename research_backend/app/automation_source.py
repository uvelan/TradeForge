"""Internal BID candle adapter for the simulation evaluator. No archive catalog writes."""

from typing import Literal

from . import london_setup
from .arrival_policy import (
    MODE_VERSIONS,
    SIMULATED_ARRIVAL,
    SIMULATION_MODE,
    simulation_authority,
)
from .indicator_coverage import open_intervals
from .indicator_engine import Evaluation, EvidenceBar, IndicatorSpec
from .recording_engine import FRAMES, slots
from .smt_causal import ArchiveRequest, FrozenFeed
from .strategy_catalog import BINDING_POLICY_VERSION
from .strategy_definitions import StrategyDefinitionV2, validate_definition
from .strategy_evaluation_sources import (
    EVALUATOR_VERSION,
    CoverageLane,
    StrategyCoordinator,
    indicator_request,
    produce,
    producer_minimum,
    required_series,
)
from .strategy_evaluator import EvaluationMachine
from .strategy_evidence import fingerprint

SOURCE = "MT5_TICK_RECORDING"
POLICY = f"RECORDING_BID_CLOSE_V1:E{EVALUATOR_VERSION}:B{BINDING_POLICY_VERSION}:{london_setup.VERSION}"
Source = Literal["MT5_TICK_RECORDING"]


# These types are private to the worker. Public archive request models remain unchanged.
class RecordingFeed(FrozenFeed):
    source: Source


class RecordingQuery(ArchiveRequest):
    source: Source


class RecordingEvaluation(Evaluation):
    source: Source


def validate(row, london=False, *, instrument_source="MT5_SAVED"):
    raw = row["definition"]
    if row["status"] != "READY_FOR_EVALUATION":
        raise ValueError("Choose a ready strategy version")
    if raw.get("schema_version") != 2:
        raise ValueError("Requires a schema 2 strategy. Midnight runs retain their own evidence policy.")
    if raw["availability_modes"] != [SIMULATION_MODE]:
        raise ValueError("Strict recorded strategies require independently attested arrivals")
    checked = validate_definition(raw)
    if not checked["valid"] or checked["configuration_fingerprint"] != row["configuration_fingerprint"]:
        raise ValueError("Saved strategy failed fingerprint or policy validation")
    definition = StrategyDefinitionV2.model_validate(checked["definition"])
    for binding in (definition.instruments.primary, definition.instruments.comparison):
        if not binding:
            continue
        if binding.source != instrument_source or binding.price_basis != "BID" or binding.modeled_delay_seconds:
            raise ValueError(f"Use {instrument_source.replace('_SAVED', ' saved')} BID with zero modeled delay on each instrument")
    for dep in definition.indicators:
        if dep.settings.get("reference_mode") == "native" or dep.settings.get("history_start") is not None:
            raise ValueError("Only recording-local aggregated history is available")
    if london and (
        definition.instruments.primary.symbol != "EURUSD"
        or not definition.instruments.comparison
        or definition.instruments.comparison.symbol != "GBPUSD"
        or definition.trade_intent.role != "PRIMARY"
        or definition.timeframes.trigger != "M1"
    ):
        raise ValueError(
            "London CISD v1 requires EURUSD primary, GBPUSD comparison and an M1 primary trigger"
        )
    return definition


def binding(definition, role):
    return definition.instruments.primary if role == "PRIMARY" else definition.instruments.comparison


def requirements(definition, london):
    keys = required_series(definition)
    if london:
        keys.update({("PRIMARY", "M1"), ("COMPARISON", "M1")})
    return sorted(keys)


def warmup_minutes(definition):
    needed = 5
    by_id = {d.id: d for d in definition.indicators}
    for dep in definition.indicators:
        count = producer_minimum(dep, by_id)
        needed = max(needed, count * FRAMES[dep.timeframe])
    return needed


def freeze(definition, recording, minutes, start, cutoff, london, *, source=SOURCE):
    """Hash each contiguous, fully observed prefix before any producer sees its rows."""
    feeds, bars, coverage, pins = {}, {}, {}, {}
    feed_type = RecordingFeed if source == SOURCE else FrozenFeed
    calendar = definition.instruments.calendar
    for role, frame in requirements(definition, london):
        symbol = binding(definition, role).symbol
        name = f"{role}:{frame}"
        step = FRAMES[frame] * 60
        end = cutoff // step * step
        intervals = open_intervals(start, end, calendar)
        if intervals != [(start, end)]:
            raise ValueError(f"{name} crosses an unavailable calendar interval")
        candles = slots(minutes[symbol], start * 1000, end * 1000, frame)
        if not candles or any(c["status"] != "OBSERVED" for c in candles):
            raise ValueError(f"{name} has missing or partial candles")
        series = tuple(
            (
                EvidenceBar(time=c["open_ms"] // 1000, **c["bid"], available_at=c["open_ms"] // 1000 + step),
                c["open_ms"] // 1000 + step,
            )
            for c in candles
        )
        digest = fingerprint([b.model_dump() for b, _ in series])
        pin = {"id": f"recording/{recording['recording_id']}/{symbol}/{frame}", "sha256": digest}
        feed = feed_type(
            source=source,
            symbol=symbol,
            timeframe=frame,
            feed_id=recording["feed_id"],
            price_basis="BID",
            partitions=[pin],
            dataset_id=pin["id"],
            calendar=calendar,
            start=start,
            end=end,
        )
        due = tuple(range(start + step, end + 1, step))
        if tuple(t for _, t in series) != due:
            raise ValueError(f"{name} has non-contiguous timestamps")
        provenance = {
            "context_authority": simulation_authority(source),
            "context_partitions": [pin],
            "availability_mode": SIMULATION_MODE,
            "availability_mode_version": MODE_VERSIONS[SIMULATION_MODE],
            "simulation_calendar": calendar.model_dump(),
            "delay_seconds": 0,
            "availability_policy": SIMULATED_ARRIVAL,
            "recording_policy": recording.get("policy", POLICY),
        }
        feeds[name] = feed
        pins[name] = pin
        bars[symbol, frame] = series
        coverage[name] = CoverageLane(name, due, due, (), provenance)
    return feeds, bars, coverage, pins


def evaluate(definition, recording, minutes, start, first, cutoff, check, after=None, *, bi5=False):
    london = bool(recording["london"])
    source = "DUKASCOPY_SAVED" if bi5 else SOURCE
    model = Evaluation if bi5 else RecordingEvaluation
    feeds, bars, coverage, pins = freeze(definition, recording, minutes, start, cutoff, london, source=source)
    lanes = {(feed.symbol, feed.timeframe): key for key, feed in feeds.items()}

    def load(query, left, right, step, **_):
        key = lanes.get((query.symbol, query.timeframe))
        if (
            not key
            or query.source != source
            or query.feed_id != recording["feed_id"]
            or query.price_basis != "BID"
            or query.cutoff != cutoff
            or left != start
            or step != FRAMES[query.timeframe] * 60
            or right != feeds[key].end
            or [p.model_dump() for p in query.partitions] != [pins[key]]
        ):
            raise ValueError("Producer requested data outside the recording prefix")
        return {"rows": bars[query.symbol, query.timeframe], "evidence": coverage[key].provenance}

    request = indicator_request(
        next(iter(feeds.values())), cutoff, IndicatorSpec(id="market_structure"), model
    )
    coordinator = StrategyCoordinator(request, loader=load)
    evidence = produce(
        definition,
        feeds,
        coordinator,
        coverage,
        cutoff,
        first,
        check_budget=check,
        evaluation_model=model,
        archive_model=ArchiveRequest if bi5 else RecordingQuery,
    )
    identity = {
        "strategy_version_id": recording["version_id"],
        "configuration_fingerprint": recording["fingerprint"],
        "recording_id": recording["recording_id"],
        "feed_id": recording["feed_id"],
        "warmup_start": start,
        "evaluation_start": first,
        "evaluator_version": EVALUATOR_VERSION,
        "policy": recording.get("policy", POLICY),
        "binding_policy_version": BINDING_POLICY_VERSION,
        "london": london,
    }
    machine = EvaluationMachine(
        definition,
        evidence,
        identity,
        first if after is None else after + 1,
        recording["until_ms"] // 1000,
        check_budget=check,
        rearm_after=after,
        simulation_source=simulation_authority(source),
    )
    trace = machine.run(cutoff)
    trace.pop("resource_counts", None)
    trace.update(inputs=pins, source=source, simulation=True, coverage_verified=False, identity=identity)
    role = definition.trade_intent.role
    symbol = binding(definition, role).symbol
    trace["reference_price"] = bars[symbol, definition.timeframes.trigger][-1][0].close
    if trace["state"] == "TRIGGER_QUALIFIED" and trace["trigger_activated_at"] != cutoff:
        trace.update(state="BLOCKED", reason="TRIGGER_OUTSIDE_CURRENT_CLOSE", entry_intent=None)
    if london:

        def market(pair, key):
            return {"candles": [b.model_dump() for b, _ in bars[pair, "M1"]], "partitions": [pins[key]]}

        report = london_setup.evaluate(
            market("EURUSD", "PRIMARY:M1"),
            market("GBPUSD", "COMPARISON:M1"),
            cutoff,
            {"period": 2, "tolerance_bps": 0.5, "confirmation_bars": 1},
        )
        direction = "bullish" if definition.trade_intent.direction == "LONG" else "bearish"
        match = next(
            (
                c
                for c in report["candidates"]
                if c["state"] == "MATCHED" and c["direction"] == direction and c["decision_at"] == cutoff
            ),
            None,
        )
        trace["london"] = {
            "version": london_setup.VERSION,
            "window": report["window"],
            "match": match,
            "candidates": [
                {k: c.get(k) for k in ("state", "reason", "direction", "decision_at")}
                for c in report["candidates"]
            ],
        }
        if trace["state"] == "TRIGGER_QUALIFIED" and not match:
            trace.update(state="BLOCKED", reason="NO_SAME_CLOSE_LONDON_CISD", entry_intent=None)
    return trace
