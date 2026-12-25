"""Local strategy compatibility. No dispatch, broker probes, user files or registry writes."""
from hashlib import sha256
from pathlib import Path
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from . import db
from .markets.contracts import digest
from .markets.instrument_registry import RegistryRoute

router = APIRouter(prefix="/strategies", route_class=RegistryRoute)
State = Literal["ALL", "RESEARCH_ONLY", "PAPER_ELIGIBLE", "SUSPENDED", "RETIRED"]
Market = Literal["ALL", "FX", "INDIA"]
Origin = Literal["ALL", "BUILTIN", "SAVED"]
VERSION = 1


class Excluded(ValueError):
    """A fixed public explanation supplied solely by a local adapter."""


# These named implementation files define the scope of the code pin. Never
# follow a file reference, broker alias or URL supplied by a saved definition.
ENGINES = {
    "builder": """strategy_definitions strategy_catalog strategy_evaluation_sources strategy_evaluator
        strategy_evidence strategy_binding strategy_evaluation_routes strategy_evaluation_budget
        automation_source portfolio_tape portfolio_risk forward_engine strategy_sources.json
        historical_strategy_inputs historical_strategy_engine
        lab_engine automation_template strategy_routes crt smt_causal fvg order_blocks market_structure
        liquidity london_setup indicator_coverage""",
    "midnight": """strategy_midnight strategy_midnight_runs midnight_rules.json midnight_calendar
        midnight_versions midnight_detector midnight_execution midnight_market midnight_external
        midnight_normalized midnight_reference midnight_adaptive""",
    "crt": """three_candle_backtest three_candle_crt crt_sessions crt_confluence crt_entries
        crt_ny crt_phase7 crt_ranges crt_peers crt_forward""",
    "watch": "recording_watch recording_engine tick_history",
    "cash": """markets/portfolio markets/forward markets/structure markets/validation markets/tape
        markets/calendar markets/studies""",
    "daily": "markets/daily_engine markets/daily_workspace markets/daily_store markets/daily_history",
    "breakout": "backtest tick_replay markets/auto_breakout",
    "baseline": """paper_baselines paper_cycle paper_session paper_budget paper_orders paper_pool_ledger
        paper_runtime paper_goals paper_activation activation_rules strategy_dispatch strategy_arbitration evaluation_pool
        markets/paper_quotes markets/feature_readiness markets/feature_cache markets/feature_projection
        markets/eligibility markets/instrument_registry strategy_catalog strategy_definitions strategy_evaluator
        portfolio_risk markets/portfolio fvg""",
}


def _codes():
    root = Path(__file__).parent
    hashes = {}
    for name in set(" ".join(ENGINES.values()).split()):
        path = root / (name if name.endswith(".json") else name+".py")
        try:
            hashes[name] = sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        except OSError:
            hashes[name] = None
    return {engine: digest({name: hashes[name] for name in names.split()})
            if all(hashes[name] for name in names.split()) else None for engine, names in ENGINES.items()}


def _title(value, fallback):
    # Display ordinary local names. Never echo a description, path, contact,
    # access string, URL, exception, rule body or arbitrary source reference.
    if (not isinstance(value, str) or not re.fullmatch(r"[\w .·&()+–-]{1,100}", value)
            or re.search(r"(?i)token|secret|auth|password|credential|api.?key|bearer|www\.|https?|"
                         r"[\w-]{24,}|\d{10,}|[a-z0-9-]+\.[a-z]{2,}\b", value)):
        return fallback
    return value.strip() or fallback


def _card(codes, spec):
    # Only the common public fields leave the adapter. Secrets in nested saved
    # settings (e.g. a legacy fee schedule URL) contribute solely to a digest.
    spec = dict(spec)
    engine = spec.pop("engine")
    raw = spec.pop("raw")
    config = spec.pop("config_digest", None)
    origin = spec.setdefault("origin", "BUILTIN")
    ref = spec["source_ref"]
    if not isinstance(ref, str):
        ref = spec["source_ref"] = digest(repr(ref))
    if origin == "SAVED":
        spec["title"] = _title(spec["title"], spec["family"]+" · saved version")
        if not re.fullmatch(r"(?:SV-[a-f0-9]{32}|[a-f0-9]{64})", ref):
            spec["source_ref"] = digest(ref)
    definition = sha256(raw).hexdigest() if isinstance(raw, bytes) else digest(raw)
    spec.update(id=digest([VERSION, origin, engine, ref]), definition_digest=definition,
                configuration_digest=config or definition, code_digest=codes[engine],
                order_authority=False)
    if not codes[engine]:
        spec.update(state="SUSPENDED", capabilities=[],
                    reasons=["Implementation files unavailable. Restore the matching release."])
    return dict(spec, contract_digest=digest(spec))


def _invalid(engine, row, reason="Invalid saved evidence. Inspect the original version."):
    fx = engine == "builder"
    ref = row["version_id" if fx else "id"]
    venue = "FX" if fx else row["venue"]
    raw = row["definition" if fx else "payload"]
    version = row["version" if fx else "revision"]
    if type(version) is not int:
        version = "Unknown"
    return dict(engine=engine, raw=raw, origin="SAVED", source_ref=ref,
                title="Unverified saved version", family="Unverified", version=str(version), schema_version=None,
                market="FX" if venue == "FX" else "INDIA", venues=[venue] if venue in ("FX","NSE","BSE") else [],
                state="SUSPENDED", capabilities=[], symbols=[], timeframes=[], peers=[], lesson=None,
                reasons=[reason],
                data_requirements=["Verified saved definition and configuration"],
                **dict.fromkeys(("horizon", "price_basis", "calendar", "warmup", "decision_time", "entry",
                                 "invalidation", "expiry", "management", "cost_model", "resource_budget"),
                                "Unverified"))


def _pages(conn, sql, order):
    # PostgreSQL buffers regular cursors. Read only strategy tables and rule
    # rows, in bounded batches under the same repeatable snapshot.
    offset = 0
    while True:
        rows = conn.execute(sql+" ORDER BY "+order+" LIMIT 128 OFFSET ?", (offset,)).fetchall()
        yield from rows
        if len(rows) < 128:
            break
        offset += len(rows)


def _specs(conn):
    from . import strategy_compat_families as families, strategy_compat_fx as fx
    yield from families.builtins()
    yield from fx.builtins()
    sources = [
        ("builder", fx.saved, """SELECT strategy_id, version_id, version, status, definition,
            configuration_fingerprint, EXISTS(SELECT 1 FROM strategy_versions a
            WHERE a.strategy_id=v.strategy_id AND a.status='ARCHIVED') AS archived
            FROM strategy_versions v""", "strategy_id, version"),
        ("cash", families.cash_saved, """SELECT id,venue,name,revision,payload FROM cash_rule""",
         "venue,name,revision"),
        ("daily", families.daily_saved, """SELECT id,venue,symbol,kind,name,revision,payload
            FROM daily_research WHERE kind='RULE'""", "venue,symbol,name,revision"),
    ]
    for engine, adapt, query, order in sources:
        for row in _pages(conn, query, order):
            try:
                ref = row["version_id" if engine=="builder" else "id"]
                if not isinstance(ref, str) or type(row["version" if engine=="builder" else "revision"]) is not int:
                    raise ValueError("Invalid saved identity")
                yield adapt(dict(row))
            except Excluded as error:
                yield _invalid(engine, row, str(error))
            except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, RecursionError):
                # One unreadable legacy version must stay visible and must not
                # remove any other version or echo its validation payload.
                yield _invalid(engine, row)


@router.get("/compatibility")
def compatibility(offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=100)] = 50,
                  q: Annotated[str, Query(max_length=160)] = "", market: Market = "ALL",
                  origin: Origin = "ALL", state: State = "ALL"):
    codes = _codes()
    counts = dict(all=0, saved=0, builtin=0, paper_eligible=0, research_only=0, suspended=0, retired=0)
    items, total = [], 0
    with db.transaction() as conn:
        conn.execute("BEGIN")
        for spec in _specs(conn):
            item = _card(codes, spec)
            for key in ("all", item["origin"].lower(), item["state"].lower()):
                counts[key] += 1
            if any(wanted not in ("ALL", item[name]) for name, wanted in
                   (("market",market), ("origin",origin), ("state",state))):
                continue
            haystack = " ".join((item["title"], item["family"], item["source_ref"], item["version"],
                                 item["horizon"], *item["symbols"], *item["venues"], *item["peers"],
                                 *item["timeframes"], *item["capabilities"])).casefold()
            if not all(word in haystack for word in q.casefold().split()):
                continue
            if offset <= total < offset+limit:
                items.append(item)
            total += 1
    return dict(version=VERSION, order_authority=False, items=items, total=total,
                offset=offset, limit=limit, counts=counts)
