"""Read a pinned, current recorder book for paper use. No feed, order or write path."""
from datetime import date

from fastapi import HTTPException

from ..paper_budget import Blocked, require
from . import eligibility, feature_cache, feature_checks, instrument_registry as registry
from . import providers, stream_integrity as proof, stream_plan, stream_store

MAX_EVENTS = 4096


def _registration(conn, primary, leg, at):
    # An observation plan can follow dates without an operator-declared registry.
    # Its synthetic window ID must never substitute for an actual dated receipt.
    window = leg["window"]
    day = stream_plan._day(primary["venue"], at)
    current = registry.current_id(conn, day)
    require(current and current == window[0], "REGISTRY_REQUIRED")
    saved = registry.read(conn, current)
    item = next((i for i in saved["instruments"] if i["identity"] == leg["identity"]), None)
    require(item and item["venue"] == primary["venue"] and item["symbol"] == primary["symbol"]
            and all(item[k] == leg[k] for k in ("mapping_version", "provider", "scale")),
            "MAPPING_CHANGED")
    return saved, item


def _raw(conn, state, item, mark, after):
    identity = item["identity"]
    seq, quote_seq = state["seq"], mark["quote_seq"]
    require(1 <= quote_seq <= seq, "NO_QUOTE")
    require(mark["source_id"] and mark["source_id"] == state["source_id"], "OFF_SOURCE")
    require((mark["observed_ms"], mark["ordinal"]) ==
            (state["watermarks"].get(identity), state["last_ordinals"].get(identity)), "BOOK_CHANGED")
    require(mark["last_gap_seq"] < quote_seq, "GAP")
    # A late correction may have arrived after a gap but describe the book
    # before it. Require actual market time outside the missing interval.
    require(not mark["gaps_truncated"] and all(
        mark["observed_ms"] >= (g["end_ms"] or g["received_ms"]) for g in mark["gaps"]), "GAP")
    if after is not None:
        require(type(after) is int and 0 <= after <= seq, "INVALID_CURSOR")
        require(seq-after <= MAX_EVENTS, "EVENT_OVERFLOW")

    # The cache intentionally stores prices without size. Recover the exact
    # occurrence (including ordinal and revisions), never depth from a neighbour.
    # A mark-only read disregards the consumer cursor. Still verify the raw
    # suffix to the current head, bounded to one maximum-sized recorder packet.
    row, events = None, []
    covered_until = None
    empty_poll = False
    lower = min(after, quote_seq-1) if after is not None else quote_seq-1
    require(seq-lower <= stream_store.MAX_ROWS, "BOOK_UNAVAILABLE")
    for _, block in proof.blocks(conn, state, lower, seq-lower):
        for raw in block["rows"]:
            if raw["identity"] != identity or raw["seq"] <= lower:
                continue
            sourced = raw.get("source_id") == state["source_id"]
            require(sourced or (raw["kind"] == "GAP" and raw.get("source_id") is None), "OFF_SOURCE")
            if raw["seq"] == quote_seq:
                require(block["generation"] == state["generation"], "WAITING_FOR_SOURCE")
                row = raw
                covered_until = block["end_cursor"]
            if raw["kind"] == "GAP" and (raw["seq"] > quote_seq or raw["reason"] == "NO_TICKS"):
                require(item["provider"] == "MT5" and sourced and raw["reason"] == "NO_TICKS"
                        and "start_ms" in raw and raw["start_ms"] < raw["end_ms"]
                        <= min(state["cursor"], raw["received_ms"]), "GAP")
            if raw["seq"] > quote_seq:
                # Empty MT5 reads prove continuity only when their verified
                # intervals join the last quote's batch all the way to the head.
                if (raw["kind"] == "GAP" and raw["start_ms"] == covered_until
                        and block["generation"] == state["generation"]):
                    empty_poll = True
                    covered_until = raw["end_ms"]
                else:
                    covered_until = None
            if after is not None and raw["seq"] > after:
                # Barrier checks consume every intermediate touch, not only
                # the latest mark that passes the eligibility check below.
                if raw["kind"] != "GAP":
                    require(raw["bid"] % item["tick_size"] == raw["ask"] % item["tick_size"] == 0,
                            "OFF_TICK")
                events.append(raw)
    require(row and row["kind"] in ("QUOTE", "REVISION")
            and all(row[k] == mark[k] for k in ("observed_ms", "received_ms", "ordinal", "bid", "ask")),
            "BOOK_CHANGED")
    quiet = (empty_poll and covered_until == state["cursor"] and covered_until > mark["observed_ms"]
             and row["kind"] == "QUOTE" and not row["late"] and item["provider"] == "MT5")
    return row, events, quiet


def _read(conn, revision, identity, at, lookback, after, protecting):
    require(conn.in_transaction, "SNAPSHOT_REQUIRED")
    require(type(at) is int and 0 <= at <= providers.now(), "INVALID_CLOCK")
    plan = stream_plan.read(conn)
    require(plan["enabled"] and plan["revision"] == revision, "PLAN_CHANGED")
    request = feature_checks.Request(revision=revision, primary=identity, frame="M1", lookback=lookback)
    check = feature_checks.assess(conn, request, at)
    leg, assessment = check["legs"][0], check["assessment"]
    primary = assessment["primary"]
    require(primary["identity"] == identity and primary["status"] == "OPEN", "MARKET_UNAVAILABLE")
    require(primary["active"], "TRANSPORT_UNAVAILABLE")
    saved, item = _registration(conn, primary, leg, at)

    stream = leg["stream_id"]
    state = stream_store._load(conn, stream)
    # Fresh quotes can straddle a minute boundary.
    mark = feature_cache.read(conn, stream, identity, at_ms=at, minutes=2)
    require(all(state[k] == leg[k] == mark[k] for k in ("seq", "checkpoint", "generation"))
            and state["cursor"] == mark["cursor"], "STREAM_BEHIND")
    require(mark["quote_seq"], "NO_QUOTE")
    require(leg["window"][1] <= mark["observed_ms"] <= mark["received_ms"] <= mark["published_ms"] <= at
            and mark["observed_ms"] <= state["cursor"] <= at, "INVALID_CLOCK")
    row, events, covered = _raw(conn, state, item, mark, after)
    quote = eligibility.Quote(transport="CONNECTED",
        **{k: item[k] for k in ("identity", "provider", "provider_symbol", "mapping_version")},
        **{k: row[k] for k in ("observed_ms", "received_ms", "bid", "ask")})
    declared = registry.Declaration.model_validate({k: item[k] for k in registry.Declaration.model_fields})
    hours = registry.snapshot(conn, declared, date.fromisoformat(saved["day"]))
    result = eligibility.evaluate(item, quote, at, saved["created_ms"], saved["id"] == leg["window"][0],
                                  hours["digest"])
    if result["reasons"] and result["reasons"] != ["STALE"]:
        raise Blocked(result["reasons"][0])
    now = providers.now()
    require(at <= now < leg["window"][2], "INVALID_CLOCK")
    require(stream_store._active(state, now), "TRANSPORT_UNAVAILABLE")
    quiet = now - quote.observed_ms > eligibility.MAX_AGE_MS
    if quiet:
        require(protecting and covered and now - state["cursor"] <= eligibility.MAX_AGE_MS, "STALE")
    pin = dict(stream_id=stream, revision=revision, **{k: mark[k] for k in (
        "seq", "checkpoint", "generation", "source_id", "quote_seq", "cursor", "published_ms")})
    return dict(item=item, registry_id=saved["id"], quote=None if quiet else quote, row=row, pin=pin,
                assessment=assessment, events=events, quiet=quiet)


def read(conn, revision, identity, at, *, lookback=3, after=None, protecting=False):
    """Use one caller-owned transaction. Unready features do not prevent a valid exit mark."""
    try:
        return _read(conn, revision, identity, at, lookback, after, protecting)
    except Blocked:
        raise
    except (HTTPException, TypeError, ValueError, KeyError, IndexError, StopIteration,
            OverflowError, OSError, RecursionError):
        raise Blocked("BOOK_UNAVAILABLE") from None
