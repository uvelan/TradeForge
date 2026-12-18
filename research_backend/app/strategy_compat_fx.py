"""FX loader contracts. Never rehydrate a user's broker archive or invoke a worker."""
import json
import re
from typing import get_args

from . import automation_source, automation_template, lab_engine, portfolio_tape, strategy_routes
from . import strategy_definitions as schema, strategy_evaluation_sources as sources, strategy_midnight as midnight
from .indicator_coverage import MarketSchedule
from .market import FRAME_MIN
from .markets.contracts import digest
from .midnight_versions import rules_digest
from .strategy_compat import Excluded
from .strategy_evaluation_budget import DEADLINE_SECONDS

WEEK = MarketSchedule(kind="forex_weekly")
NO_BRIDGE = "Saved FX graphs have no shared paper-session adapter. The native gap trigger is a separate rule."


def _bound(value):
    if not value:
        return "Unset"
    return f"{value['count']} "+(value["timeframe"]+" bars" if value["timeframe"] else "seconds")


def _archives(model):
    # Match the packaged catalogue exactly. This is a structural check, never
    # a claim that a user's data files are present or independently attested.
    try:
        selections = sources.selection_catalog()
    except (OSError, ValueError):
        return False
    for selection in selections:
        keys = {(s["symbol"], s["timeframe"], s["source"], s["price_basis"]) for s in selection["series"]
                if MarketSchedule(**s["calendar"]) == model.instruments.calendar}
        if all((b.symbol, frame, b.source, b.price_basis) in keys
               for role, frame in sources.required_series(model)
               for b in [automation_source.binding(model, role)]):
            return True
    return False


def _workflows(raw, fingerprint, model):
    if model.availability_modes != [automation_source.SIMULATION_MODE]:
        return [], ["The strict recorded purpose requires independently attested arrivals."]
    capabilities, reasons = [], []
    if _archives(model):
        capabilities.append("Frozen archive evaluation")
    else:
        reasons.append("Source, basis, calendar or series differs from the approved archive selection.")
    if model.instruments.primary.source == "DUKASCOPY_SAVED":
        capabilities.append("Historical single attempt with verified workspace imports")
    row = dict(definition=raw, configuration_fingerprint=fingerprint, status=raw["status"])
    source = model.instruments.primary.source
    try:
        parsed = automation_source.validate(row, instrument_source=source)
    except ValueError:
        reasons.append("Tick replay requires local aggregated BID history with zero modeled delay.")
        return capabilities, reasons
    if source == "MT5_SAVED":
        capabilities.append("Recording automation")
        try:
            automation_source.validate(row, london=True)
            capabilities.append("London CISD overlay")
        except ValueError:
            pass
    try:
        if parsed.instruments.calendar.model_dump() != WEEK.model_dump():
            raise ValueError("Calendar")
        portfolio_tape.instructions(parsed)
        capabilities.append("Legacy MT5 forward simulation" if source=="MT5_SAVED" else "BI5 portfolio replay")
    except ValueError:
        reasons.append("Portfolio replay needs the default weekly calendar, supported price and risk increments, "
                       "and zero embedded costs.")
    return capabilities, reasons


def _builder(raw, ref, version, saved=None):
    checked = schema.validate_definition(raw)
    if not checked["valid"]:
        raise Excluded("The saved rule graph fails current schema or binding checks.")
    cfg, pin = checked["definition"], checked["configuration_fingerprint"]
    if saved and pin != saved["configuration_fingerprint"]:
        raise Excluded("The recomputed configuration fingerprint differs from the saved version.")
    v2 = cfg["schema_version"] == 2
    model = (schema.StrategyDefinitionV2 if v2 else schema.StrategyDefinition).model_validate(cfg)
    primary, peer = model.instruments.primary, model.instruments.comparison
    labels = sorted({dep.indicator for dep in model.indicators})
    frames = set(cfg["timeframes"].values()) | {dep.timeframe for dep in model.indicators}
    if v2:
        frames.update(frame for _, frame in sources.required_series(model))
    if "CRT" in labels:
        frames.add("H1")
    warm = automation_source.warmup_minutes(model)
    costs = model.execution
    cost_values = (costs.spread_bps, costs.slippage_bps, costs.commission_bps)
    intent = cfg.get("trade_intent", {})
    entry = intent.get("entry")
    stop, target = model.management.initial_stop, model.management.target
    caps, reasons = [], []
    if not v2:
        reasons.append("Schema 1 is read-only. Revise it as schema 2 to evaluate.")
    elif cfg["status"] != "READY_FOR_EVALUATION":
        reasons.append(f"Draft version with {len(checked['unresolved'])} unresolved fields. Save a ready revision.")
    else:
        caps, reasons = _workflows(cfg, pin, model)
    if not saved:
        reasons.append("Save a validated version before using a compatible workflow.")
    reasons.append(NO_BRIDGE)
    if caps:
        reasons.append("Input coverage, alignment and receipt checks still apply at evaluation.")
    if saved and saved["archived"]:
        caps, reasons = [], ["The strategy was archived. Historical receipts remain readable."]
    return dict(engine="builder", raw=raw, source_ref=ref, config_digest=pin, title=cfg["name"],
                family=" + ".join(labels) or "FX graph", version=str(version), schema_version=cfg["schema_version"],
                market="FX", symbols=[primary.symbol], peers=[peer.symbol] if peer else [], venues=["FX"],
                horizon="Intraday", data_requirements=[primary.source, model.availability_modes[0], *labels,
                    f"Primary delay {primary.modeled_delay_seconds} seconds"] +
                    ([f"Comparison delay {peer.modeled_delay_seconds} seconds"] if peer else []),
                price_basis=primary.price_basis, calendar=model.instruments.calendar.kind,
                timeframes=sorted(frames), warmup=f"At least {warm} minutes plus producer and alignment checks",
                decision_time="After causal publication of all required observations and matching peer evidence",
                entry=(f"{intent['direction']} {entry['kind']} on {intent['role'].lower()}"
                       if entry and intent.get("role") and intent.get("direction") else "No complete trade intent"),
                invalidation="Evaluate the saved veto graph" if cfg["invalidation"] else "Unset",
                expiry="Setup "+_bound(cfg["expiry"])+", order "+_bound(intent.get("expiry")),
                management=(f"Stop {stop.distance:g} pips, target {target.multiple:g}R"
                            +(", partial exit" if model.management.partial_exit else "")
                            +(", trailing stop" if model.management.trailing_pips else "")
                            +(", break-even" if model.management.break_even_at_r else "")
                            +(", timed exit "+_bound(cfg["management"]["time_exit"]) if model.management.time_exit else "")
                            if stop and target else "Incomplete exit policy"),
                cost_model=(f"Spread {costs.spread_bps} bps, slippage {costs.slippage_bps} bps, "
                            f"commission {costs.commission_bps} bps" if None not in cost_values else "Unset"),
                resource_budget=f"{DEADLINE_SECONDS}s cooperative evaluation deadline, "
                                f"{sources.MAX_SELECTION_SLOTS} combined archive slots",
                state="RETIRED" if saved and saved["archived"] else "RESEARCH_ONLY" if caps else "SUSPENDED",
                reasons=reasons, capabilities=caps, lesson="builder.v2.indicators."+labels[0].lower()
                if labels else "agent.abstain")


def _settings(variant, pin=None):
    rules = midnight.rules_for(variant, pin)
    return dict({k:v for k,v in rules.items() if k != "variants"},
                variant_settings=rules["variants"][variant])


def _saved_midnight(raw, row):
    # validate_midnight ordinarily opens the selected quote manifest and
    # calendar files. Rebuild the semantic and rule pins locally instead.
    model = midnight.MidnightDefinition.model_validate(raw)
    pin = model.input_pin
    if (not pin or model.timeframes != midnight.FRAMES or not model.name.strip()
            or digest(raw) != digest(model.model_dump())):
        raise Excluded("The Midnight input pin or frozen timeframe contract is incomplete.")
    expected = _settings(model.variant, pin)
    if digest(expected) != digest(model.effective_configuration):
        raise Excluded("The effective Midnight rules differ from this variant.")
    rollover = pin["version"] == 3
    required = {"id","version","quote_manifest_sha256","rules_sha256","calendar_sha256","normalized_sha256"}
    if rollover:
        required.add("previous_fx_day")
    if (pin.keys() != required or pin["version"] not in (2,3)
            or rollover and pin["previous_fx_day"] != "ny-1700-first-five-observed"
            or not rollover and model.variant in ("sequential","external","context")
            or digest({k:v for k,v in pin.items() if k!="id"}) != pin["id"]
            or pin["rules_sha256"] != rules_digest(midnight.calendars.RULES_PATH, model.variant,
                                                   legacy=midnight.legacy_external(pin))):
        raise Excluded("The Midnight calendar, rollover or rule pin is inconsistent.")
    for key in ("quote_manifest_sha256","calendar_sha256","normalized_sha256"):
        if key!="quote_manifest_sha256" and model.calendar_mode=="absent":
            if pin[key] is not None:
                raise ValueError("Unexpected calendar")
        elif not re.fullmatch("[a-f0-9]{64}", pin[key]):
            raise ValueError("Invalid input hash")
    config = digest(model.model_dump(exclude={"name","description","status"}))
    if config != row["configuration_fingerprint"]:
        raise Excluded("The Midnight semantic fingerprint differs from the saved version.")
    spec = _midnight(model.variant, expected)
    spec.update(raw=raw, config_digest=config, title=model.name, version=str(row["version"]),
                source_ref=row["version_id"], calendar="America/New_York · "+model.calendar_mode)
    if model.calendar_mode == "absent":
        spec["reasons"].append("No archived calendar is pinned. Keep each variant's original news exclusions.")
    if midnight.input_kind(pin) != "historical":
        spec["reasons"].append("The pinned manifest is not the registered historical reference.")
    if row["archived"]:
        spec.update(state="RETIRED", capabilities=[], reasons=["The saved Midnight strategy was archived."])
    elif model.status != "READY_FOR_EVALUATION":
        spec.update(state="SUSPENDED", capabilities=[], reasons=["A ready Midnight version is required."])
    return spec


def _midnight(variant, settings):
    saved_variant = variant in get_args(midnight.MidnightDefinition.model_fields["variant"].annotation)
    config = settings["variant_settings"]
    frames = sorted(midnight.FRAMES.values())
    if variant in ("context","external","normalized","reference","adaptive"):
        frames.extend(["H4","D1"])
    return dict(engine="midnight", raw=settings, source_ref="midnight/"+variant,
                title="Midnight "+variant, family="Midnight "+variant, version=settings["rule_version"],
                schema_version=3 if saved_variant else None, market="FX", venues=["FX"],
                symbols=settings["pairs"], peers=[], horizon="Intraday", timeframes=frames,
                data_requirements=["Pinned MT5 quote manifest", "Variant rules and archived or explicitly absent news"],
                price_basis="Bid signal and recorded bid/ask", calendar="America/New_York · 02:00–05:00",
                warmup="Previous session context, pivots and volume history from the pinned rule set",
                decision_time="Frozen M3 cutoff after the variant's required context",
                entry="Native timed quote entry after confirmation",
                invalidation="Native structure, continuity, calendar and geometry checks",
                expiry="Session end or earlier variant invalidation", management="Native stop and "+config["target"],
                cost_model="Recorded spread and variant latency, commission and slippage",
                resource_budget="One instrument and one eligible session per case",
                state="RESEARCH_ONLY", capabilities=["Midnight historical evaluation" if saved_variant
                                                     else "Dedicated Midnight research"],
                reasons=["Source files and calendars are verified only by the native evaluator. "
                         "No shared paper adapter or independent live-monitor qualification."],
                lesson="midnight."+variant if saved_variant else "midnight.context")


def saved(row):
    raw = json.loads(row["definition"])
    if (not isinstance(raw, dict) or type(raw.get("schema_version")) is not int
            or row["status"] != "ARCHIVED" and row["status"] != raw.get("status")):
        raise Excluded("The strategy schema or saved lifecycle state is inconsistent.")
    if raw["schema_version"] not in (1, 2, 3):
        raise Excluded("This FX strategy schema has no registered loader.")
    if not (re.fullmatch("ST-[0-9a-f]{32}", row["strategy_id"])
            and re.fullmatch("SV-[0-9a-f]{32}", row["version_id"])):
        raise Excluded("The strategy and version identifiers cannot be bound to the evaluator.")
    if raw.get("schema_version")==3:
        spec = _saved_midnight(raw, row)
    else:
        spec = _builder(raw, row["version_id"], row["version"], row)
    return dict(spec, origin="SAVED")


def _crt():
    pairs = ["EURUSD","GBPUSD","AUDUSD","NZDUSD"]
    for key, title, lesson in (
        ("phase1","Parent sweep and confirmation","strategy.crt_phase1"),
        ("phase2","Matched entries","strategy.crt_phase2"),
        ("phase3","Child and peer confirmation","strategy.crt_phase3"),
        ("sessions","Session studies","strategy.crt_sessions"),
        ("combined","Combined comparisons","strategy.crt_combined"),
        ("phase7","New York session SMT","strategy.crt_phase7"),
        ("ny-close","New York close reversal","crt.ny.close"),
        ("ny-intrabar","New York intrabar reversal","crt.ny.intrabar"),
        ("forward","Registered forward comparison","strategy.crt_forward")):
        ny = key.startswith("ny-") or key in ("phase7","forward")
        peer = ny or key in ("phase3","combined")
        frames = ["H1","H4","D1","M5"] if ny else ["D1","H1","H4","M15"]
        if key in ("phase3","combined","sessions"):
            frames += ["M1","M3","M5"]
        yield dict(engine="crt", raw=dict(study=key,frames=frames), source_ref="crt/"+key, title="CRT · "+title,
                   family="Three-candle CRT", schema_version=None, version=key, market="FX", venues=["FX"],
                   symbols=["EURUSD"] if key=="forward" else pairs, horizon="Intraday",
                   data_requirements=["Frozen same-feed bid/ask tick history","Contiguous session coverage"],
                   price_basis="Bid bars and recorded bid/ask", calendar="New York 17:00 FX day with study windows",
                   warmup="Complete study reference windows and prior sessions", timeframes=frames,
                   peers=["GBPUSD"] if key=="forward" else ["Paired same-feed series"] if peer else [],
                   decision_time=("Observed intrabar retest" if key in ("ny-intrabar","forward")
                                  else "Native confirmation and session cutoff"),
                   entry="Native comparison entry after confirmation", invalidation="Gap, expiry or invalid geometry",
                   expiry="Native session or parent boundary", management="Frozen study stop, target and time exit",
                   cost_model="Recorded spread plus study-specific extra points",
                   resource_budget="One symbol and broker per study. Historical date span below five years.",
                   state="RESEARCH_ONLY", capabilities=["Registered comparison" if key=="forward" else "CRT study"],
                   reasons=["Shared replay and stream parity is unverified. Intrabar timing requires observed ticks."],
                   lesson=lesson)


def builtins():
    yield dict(engine="breakout", raw=dict(rule="prior-range", target_r=2, max_bars=12),
               source_ref="fx/prior-range", title="Previous-bar breakout", family="FX breakout",
               schema_version=None, version="2", market="FX", venues=["FX"], symbols=[], peers=[],
               horizon="Bar-based", data_requirements=["Contiguous complete candles", "Matching quotes for tick replay"],
               price_basis="Source candles or paired bid and ask ticks", calendar="Bound source trading sessions",
               warmup="At least 25 complete candles", timeframes=list(FRAME_MIN),
               decision_time="Close outside the prior high or low", entry="Next open or eligible tick in replay",
               invalidation="Skip invalid stop geometry. Ambiguous bar outcomes stay unresolved.",
               expiry="12 bars by default", management="Two-bar extreme stop and configurable reward multiple",
               cost_model="Gross OHLC study or executable spread, slippage and commission on ticks",
               resource_budget="One symbol and timeframe per request",
               state="RESEARCH_ONLY", capabilities=["Next-bar backtest", "Tick replay"],
               reasons=["No shared session adapter for this research breakout rule."], lesson="data.ohlc")
    yield _builder(automation_template.starter(), "forward/mt5-gap", 1)
    for raw in lab_engine.library():
        yield _builder(raw, "forex-lab/"+digest(raw), 1)
    for side in ("bullish","bearish"):
        yield _builder(strategy_routes.template_v2(side), "builder/"+side, 2)
    for variant in (*get_args(midnight.MidnightDefinition.model_fields["variant"].annotation),
                    "normalized","reference","adaptive"):
        yield _midnight(variant, _settings(variant))
    yield from _crt()
