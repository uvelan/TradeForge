"""Paper-only M1 signal rules on a single frozen readiness assessment.

The schema 2 payload is a trigger, not a standalone execution configuration.
Only the enclosing paper session owns intent, budgets, costs and fill policy.
"""

from typing import Literal

from . import fvg, strategy_catalog, strategy_definitions as schema
from .indicators import Bar
from .markets.contracts import valid_symbol
from .markets.eligibility import MAX_AGE_MS
from .markets.feature_projection import MINUTE, OVERLAP
from .markets.feature_readiness import MAX_INT, PRICE_FIELDS
from .strategy_evaluator import predicate

_FX = ("EURUSD", "GBPUSD", "AUDUSD", "NZDUSD")
_FAST, _SLOW = 5, 6


# Do not expand the archived two-symbol schema or its pair/SMT evaluator.
class _Instrument(schema.InstrumentBinding):
    symbol: Literal["EURUSD", "GBPUSD", "AUDUSD", "NZDUSD"]


class _Bindings(schema.InstrumentBindings):
    primary: _Instrument
    comparison: None = None


class _GapSignal(schema.StrategyDefinitionV2):
    instruments: _Bindings


def _fx_trigger(symbol):
    calendar = schema.StrategyCalendar(kind="forex_weekly")
    settings = strategy_catalog.effective_settings("FVG", {}, calendar.model_dump())
    return _GapSignal(
        name=f"{symbol} M1 gap formation v1",
        schema_version=2,
        defaults_policy="STRATEGY_DEFAULTS_V2",
        availability_modes=["HISTORICAL_SIMULATION"],
        instruments=_Bindings(
            primary=_Instrument(symbol=symbol, source="MT5_SAVED", price_basis="BID", modeled_delay_seconds=0),
            calendar=calendar),
        timeframes=dict(context="M1", trigger="M1"),
        indicators=[dict(id="gap", indicator="FVG", algorithm_version=1, role="PRIMARY",
                         timeframe="M1", settings=settings)],
        trigger=dict(type="GROUP", id="formation", operator="ALL", children=[
            dict(type="RULE", id="active", dependency="gap", observation="FVG_STATE",
                 operator="EQ", expected="ACTIVE", selection="LATEST_ELIGIBLE",
                 evidence=dict(state="HISTORICAL", purpose="HISTORICAL_SIMULATION", max_age_seconds=60))
        ]))


def lookback(item):
    if not isinstance(item, dict):
        raise ValueError("Missing paper baseline instrument")
    venue, symbol = item.get("venue"), item.get("symbol")
    if venue == "FX" and symbol in _FX:
        return 3
    if venue in ("NSE", "BSE") and isinstance(symbol, str) and valid_symbol(venue, symbol):
        return _SLOW + 1
    raise ValueError("Unsupported paper baseline instrument")


def definition(item):
    """Return a fresh JSON contract to pin beside the session's registry and policy."""
    size = lookback(item)
    common = dict(version=1, venue=item["venue"], symbol=item["symbol"], price_basis="BID",
                  frame="M1", lookback=size, scope="PAPER_SIGNAL_ONLY", input="FEATURE_V1")
    if item["venue"] == "FX":
        trigger = _fx_trigger(item["symbol"])
        return dict(**common, id="FX_GAP_V1", schema_version=2, directions=["BUY", "SELL"],
                    rule=dict(strategy=trigger.model_dump(mode="json", exclude_unset=True),
                              direction_by_gap={"BULLISH": "BUY", "BEARISH": "SELL"}))
    # The capture has quote counts, not traded volume. This is a separate close-only
    # trend variant, not the portfolio engine's VWAP/volume-filtered trade series.
    return dict(**common, id="CASH_TREND_V1", schema_version=1, directions=["BUY"],
                rule=dict(fast=_FAST, slow=_SLOW, reference="PRIOR_CLOSES",
                          condition="FAST_GT_SLOW_AND_NEW_CLOSE_GT_PREVIOUS"))


def _int(value, minimum=0, maximum=MAX_INT):
    return type(value) is int and minimum <= value <= maximum


def _valid_bar(bar, start, tick):
    if (not isinstance(bar, dict) or bar.get("closed") is not True or bar.get("gap") or bar.get("reason")
            or not _int(bar.get("count"), 1) or not _int(bar.get("start_ms"))
            or not _int(bar.get("end_ms")) or bar["start_ms"] != start or bar["end_ms"] != start + MINUTE):
        return False
    for side in ("bid", "ask"):
        prices = bar.get(side)
        if not isinstance(prices, dict) or not all(
                _int(prices.get(k), 1, 10**12) and prices[k] % tick == 0 for k in PRICE_FIELDS):
            return False
        if not all(prices["low"] <= prices[k] <= prices["high"] for k in ("open", "close")):
            return False
    return all(bar["bid"][k] <= bar["ask"][k] for k in PRICE_FIELDS)


def _aligned(item, assessment, size):
    """Require the exact primary, cutoff and history selected for this rule."""
    at, bars, point = (assessment.get(k) for k in ("at_ms", "bars", "primary"))
    if (assessment.get("ready") is not True or assessment.get("reasons") != []
            or assessment.get("order_authority") is not False or assessment.get("peers") != []
            or assessment.get("frame") != "M1" or assessment.get("lookback") != size
            or not _int(at) or at % MINUTE < OVERLAP or not isinstance(bars, list) or len(bars) != size
            or not isinstance(point, dict) or not item.get("identity")
            or any(point.get(k) != item[k] for k in ("identity", "venue", "symbol"))):
        return False
    end = at - at % MINUTE
    if (point.get("ready") is not True or point.get("reasons") != []
            or point.get("active") is not True or point.get("source_ok") is not True
            or point.get("status") != "OPEN" or point.get("available_bars") != size
            or point.get("last_close_ms") != end or point.get("expected_close_ms") != end
            or not _int(point.get("age_ms"), 0, min(MAX_AGE_MS, at - end))
            or not _int(point.get("receipt_lag_ms"), 0, point["age_ms"])):
        return False
    tick = item.get("tick_size")
    return _int(tick, 1) and all(_valid_bar(bar, end - (size - i)*MINUTE, tick) for i, bar in enumerate(bars))


def _gap(rule, bars, cutoff_ms):
    trigger = _GapSignal.model_validate(rule["strategy"])
    dep, = trigger.indicators
    condition, = trigger.trigger.children
    calendar = trigger.instruments.calendar
    params = fvg.FVGRules(**dep.settings, market_schedule=calendar)
    # All three bars become usable together at this cut. Never invent earlier
    # availability or claim an independently verified archival publication.
    cutoff = cutoff_ms // 1000
    rows = [(Bar(time=bar["start_ms"] // 1000, **{k: bar["bid"][k] for k in PRICE_FIELDS}), cutoff)
            for bar in bars]
    provenance = dict(source="PAPER_FEATURE_V1", symbol=trigger.instruments.primary.symbol,
                      timeframe=dep.timeframe, price_basis="BID")
    result = fvg.evaluate_fvg(rows, 60, cutoff, params, fvg.FVGDelivery(), provenance, True)
    if len(result["formations"]) != 1:
        return None
    event, = result["formations"]
    if (event["algorithm_version"] == dep.algorithm_version
            and event["confirmation_time"] == bars[-1]["end_ms"] // 1000
            and predicate(condition, strategy_catalog.OBSERVATIONS[condition.observation], event)):
        return rule["direction_by_gap"].get(event["direction"])
    return None


def signal(item, assessment):
    """Return a direction or abstain. No account access, execution or external I/O."""
    try:
        config = definition(item)
    except ValueError:
        return None
    if not isinstance(assessment, dict) or not _aligned(item, assessment, config["lookback"]):
        return None
    rule, bars = config["rule"], assessment["bars"]
    if config["id"] == "FX_GAP_V1":
        side = _gap(rule, bars, assessment["at_ms"])
    else:
        closes = [bar["bid"]["close"] for bar in bars]
        prior = closes[:-1]
        # Compare the two means by cross multiplication. Keep the new bar out of both.
        trending = sum(prior[-rule["fast"]:]) * rule["slow"] > sum(prior) * rule["fast"]
        side = "BUY" if trending and closes[-1] > prior[-1] else None
    return side if side in config["directions"] else None
