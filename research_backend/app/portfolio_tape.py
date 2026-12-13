"""Pin verified BI5 sources, preserve source order, and evaluate only sealed BID prefixes."""

import json
import zlib
from decimal import Decimal
from hashlib import sha256

from .analysis_evidence import canonical
from .automation_source import binding, evaluate, requirements, validate, warmup_minutes
from .historical_import import FEED
from .indicator_coverage import MarketSchedule, open_intervals
from .portfolio_risk import MINUTE, POLICY, Order
from .recorded_market_entry import MAX_GAP_MS
from .recorded_session import read_session
from .recording_engine import FRAMES, _add
from .strategy_evaluation_budget import deadline
from .strategy_evaluation_sources import EVALUATOR_VERSION
from .strategy_evidence import fingerprint

VERSION = f"{POLICY}:E{EVALUATOR_VERSION}"


def pin(conn, symbols, start, end):
    """One bracketing observation before the start and one liquidation quote at or after the end."""
    chunks, pins, anchors, terminal, opening = {}, {}, {}, {}, {}
    for symbol in sorted(symbols):
        rows, sources, _, _ = read_session(conn, symbol, max(0, start // 1000 - 60), end // 1000 + 61, [])
        before = next((i for i in range(len(rows) - 1, -1, -1) if rows[i]["time_ms"] <= start), None)
        after = next((i for i, r in enumerate(rows) if r["time_ms"] >= end), None)
        if before is None or after is None:
            raise ValueError(f"{symbol} requires a quote at or before start and at or after end")
        # Retain every opening observation for OHLC, while the quote at the
        # initial decision is the last ordinal at or before that timestamp.
        while before and rows[before - 1]["time_ms"] == start:
            before -= 1
        selected = rows[before : after + 1]
        left, right = selected[0]["time"], selected[-1]["time"] + 1
        if open_intervals(left, right, MarketSchedule(kind="forex_weekly")) != [(left, right)]:
            raise ValueError("Window crosses an FX closure")
        previous = selected[0]["time_ms"]
        for r in selected:
            stamp = r["time_ms"]
            if stamp - previous > MAX_GAP_MS:
                raise ValueError(f"{symbol} quote gap exceeds 60 seconds at {stamp}")
            if r["scale"] != 100000 or r["bid_units"] <= 100 or r["ask_units"] > 100_000_000:
                raise ValueError("Unsupported FX price grid")
            quote = {
                "ms": stamp,
                "symbol": symbol,
                "bid": r["bid_units"],
                "ask": r["ask_units"],
                "ordinal": r["source_order"],
                "sha256": r["source_sha256"],
            }
            if stamp <= start:
                anchors[symbol] = quote
                if stamp == start:
                    add_bar(opening.setdefault(symbol, {}), quote)
            else:
                chunks.setdefault(stamp // MINUTE, []).append(quote)
            previous = stamp
        terminal[symbol] = previous
        used = {r["source_sha256"] for r in selected}
        pins[symbol] = [src for src in sources if src["source_sha256"] in used]
    blocks = {}
    for minute, quotes in chunks.items():
        quotes.sort(key=lambda q: (q["ms"], q["symbol"], q["ordinal"]))
        raw = canonical(quotes).encode()
        blocks[str(minute)] = (sha256(raw).hexdigest(), zlib.compress(raw, 1))
    return {
        "policy": VERSION,
        "feed": FEED,
        "sources": pins,
        "anchors": anchors,
        "opening": opening,
        "terminal": terminal,
        "blocks": {m: data[0] for m, data in blocks.items()},
    }, blocks


def quotes(conn, session, manifest, left, right):
    for minute in range(left // MINUTE, right // MINUTE + 1):
        digest = manifest["blocks"].get(str(minute))
        if not digest:
            continue
        row = conn.execute(
            "SELECT payload FROM paper_blocks WHERE session=? AND minute=?", (session, minute)
        ).fetchone()
        if not row:
            raise ValueError("Missing paper tape block")
        raw = zlib.decompress(row[0])
        if sha256(raw).hexdigest() != digest:
            raise ValueError("Paper tape checksum mismatch")
        for quote in json.loads(raw):
            if left < quote["ms"] <= right:
                yield quote


def seconds(bound):
    if not bound:
        return 0
    return bound.count * (1 if bound.unit == "SECONDS" else 60 * FRAMES[bound.timeframe])


def exact(value):
    amount = Decimal(str(value))
    if amount != amount.to_integral_value():
        raise ValueError("Strategy parameters exceed the paper price or risk grid")
    return int(amount)


def scaled(value, factor):
    return exact(Decimal(str(value)) * factor) if value else 0


def instructions(model):
    intent, mgmt, risk = model.trade_intent, model.management, model.risk
    if not intent.entry or not mgmt.initial_stop or not mgmt.target or not intent.expiry:
        raise ValueError("Strategy needs fixed stop, target and expiry")
    cap = next((r.max_risk_percent for r in risk.instrument_limits if r.role == intent.role), None)
    if not all(
        (
            risk.max_simultaneous_exposure_pct,
            risk.max_session_loss_pct,
            cap,
            risk.account_risk_pct,
            risk.min_reward_risk,
        )
    ):
        raise ValueError("Missing strategy risk limits")
    if mgmt.target.multiple < risk.min_reward_risk:
        raise ValueError("Strategy reward requirement is unmet")
    if model.execution.price_basis != "BID" or any(
        (model.execution.spread_bps, model.execution.slippage_bps, model.execution.commission_bps)
    ):
        raise ValueError(
            "Use BID and zero modeled costs. The portfolio applies its own fees and executable spread."
        )
    if intent.entry.kind != "MARKET" and (not intent.entry.price or intent.entry.price.basis != "BID"):
        raise ValueError("Expected fixed BID reference level")
    stop = scaled(mgmt.initial_stop.distance, 10)
    partial = mgmt.partial_exit
    order = Order(
        symbol=binding(model, intent.role).symbol,
        side="BUY" if intent.direction == "LONG" else "SELL",
        kind=intent.entry.kind,
        price=None if intent.entry.kind == "MARKET" else scaled(intent.entry.price.value, 100000),
        stop_points=stop,
        target_points=scaled(mgmt.target.multiple, stop),
        expiry_seconds=seconds(intent.expiry),
        break_even_points=scaled(mgmt.break_even_at_r, stop),
        trailing_points=scaled(mgmt.trailing_pips, 10),
        partial_points=scaled(partial.at_r, stop) if partial else 0,
        partial_bps=scaled(partial.percent, 100) if partial else 0,
        time_seconds=seconds(mgmt.time_exit),
    )
    return order.model_dump(), {
        "trade": scaled(min(cap, risk.account_risk_pct), 100),
        "portfolio": scaled(risk.max_simultaneous_exposure_pct, 100),
        "daily": scaled(risk.max_session_loss_pct, 100),
    }


def bind(conn, config, *, instrument_source="DUKASCOPY_SAVED"):
    versions = []
    for key in config.versions:
        row = conn.execute(
            """SELECT * FROM strategy_versions WHERE version_id=? AND strategy_id NOT IN
            (SELECT strategy_id FROM strategy_versions WHERE status='ARCHIVED')""",
            (key,),
        ).fetchone()
        if not row:
            raise ValueError("Unknown or archived strategy")
        row = dict(row, definition=json.loads(row["definition"]))
        model = validate(row, instrument_source=instrument_source)
        if model.instruments.calendar.model_dump() != MarketSchedule(kind="forex_weekly").model_dump():
            raise ValueError("Use the default forex weekly calendar")
        lanes = requirements(model, False)
        if not all(binding(model, role).symbol in config.symbols for role, _ in lanes):
            raise ValueError("Missing strategy instrument")
        order, caps = instructions(model)
        span = max(FRAMES[frame] for _, frame in lanes) * MINUTE
        start = (config.start_ms + span - 1) // span * span
        first = start + ((warmup_minutes(model) * MINUTE + span - 1) // span) * span
        if first >= config.end_ms:
            raise ValueError("Window too short for strategy warm-up")
        versions.append(
            {
                "version_id": key,
                "strategy_id": row["strategy_id"],
                "name": model.name,
                "version": row["version"],
                "definition": row["definition"],
                "fingerprint": row["configuration_fingerprint"],
                "order": order,
                "caps": caps,
                "start": start,
                "first": first,
            }
        )
    return versions


def observe(state, quote):
    if not state["strategies"] or quote["ms"] < state["start_ms"]:
        return
    lane = state["minutes"][quote["symbol"]]
    bar = lane.setdefault(str(quote["ms"] // MINUTE), {})
    add_bar(bar, quote)


def add_bar(bar, quote):
    _add(
        bar,
        quote["ordinal"],
        quote["ms"],
        quote["ordinal"],
        quote["bid"] / 100000,
        quote["ask"] / 100000,
        False,
    )


def signals(state, versions, stamp, *, recording=None):
    from .strategy_definitions import StrategyDefinitionV2

    minutes = {k: {int(t): bar for t, bar in v.items()} for k, v in state["minutes"].items()}
    for version in versions:
        key = version["version_id"]
        if stamp < version["first"]:
            continue
        model = StrategyDefinitionV2.model_validate(version["definition"])
        rec = {
            "recording_id": state["tape"],
            "version_id": key,
            "fingerprint": version["fingerprint"],
            "london": False,
            "feed_id": FEED,
            "policy": VERSION,
            "until_ms": state["end_ms"],
        }
        if recording is not None:
            rec.update(recording)
        trace = evaluate(
            model,
            rec,
            minutes,
            version["start"] // 1000,
            version["first"] // 1000,
            stamp // 1000,
            deadline(),
            state["strategies"][key],
            bi5=recording is None,
        )
        if trace["terminal"]:
            state["strategies"][key] = stamp // 1000
        if len(canonical(trace)) > 262144:
            raise ValueError("Decision evidence exceeded the size limit")
        yield version, trace, fingerprint(trace)
