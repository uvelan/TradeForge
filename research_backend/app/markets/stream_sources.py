"""Read-only rolling sources. Storage reconciles overlap by identity, clock and occurrence."""
import asyncio
from contextlib import aclosing

from fastapi import HTTPException

from tradeforge import supervisor_lock
from .. import recording_source, tick_history
from . import providers, sources, stream, stream_ticks
from .contracts import Selection, digest, units
from .instrument_registry import Declaration

MAX_ROWS = 50_000
SAFE_INT = 2**53 - 1
TRANSIENT = {"SOURCE_UNAVAILABLE", "SOURCE_TIMEOUT", "RATE_LIMITED"}
TICK_ERRORS = {"UNVERIFIED_CLOCK", "AMBIGUOUS_CLOCK", "TICK_CLOCK_MISMATCH",
               "MT5_DISABLED", "INTERACTIVE_REQUIRED", "UNVERIFIED_MAPPING"}


class SourceError(RuntimeError):
    """Only a fixed public code may escape a provider adapter."""
    def __init__(self, code):
        self.code = code
        self.retryable = code in TRANSIENT
        super().__init__(code)


def _scope(items):
    if not 1 <= len(items) <= 4:
        raise SourceError("INVALID_SCOPE")
    provider, venue = items[0]["provider"], items[0]["venue"]
    if provider not in ("MT5", "KITE", "UPSTOX"):
        raise SourceError("UNSUPPORTED_PROVIDER")
    symbols, identities, aliases = set(), set(), set()
    for item in items:
        if item["provider"] != provider or item["venue"] != venue:
            raise SourceError("INVALID_SCOPE")
        try:
            entry = Declaration.model_validate({k: item[k] for k in Declaration.model_fields if k in item})
        except ValueError:
            raise SourceError("UNVERIFIED_MAPPING") from None
        if (item["identity"] != digest([venue, entry.isin or entry.symbol]) or item["scale"] != entry.scale
                or entry.provider_symbol != item["provider_symbol"] or entry.symbol != item["symbol"]
                or {"UNKNOWN_LISTING", "IDENTITY_MISMATCH", "UNVERIFIED_MAPPING"} & set(item.get("reasons", []))):
            raise SourceError("UNVERIFIED_MAPPING")
        if entry.symbol in symbols or item["identity"] in identities or entry.provider_symbol in aliases:
            raise SourceError("INVALID_SCOPE")
        symbols.add(entry.symbol)
        identities.add(item["identity"])
        aliases.add(entry.provider_symbol)
    return provider, venue


def _integer(value):
    return type(value) is int and 0 <= value <= SAFE_INT


def _gap(item, source_id, stamp, receipt, reason, until=None):
    row = dict(identity=item["identity"], source_id=source_id, observed_ms=stamp, received_ms=receipt,
               ordinal=0, bid=None, ask=None, kind="GAP", reason=reason)
    if until is not None and until > stamp:
        row.update(start_ms=stamp, end_ms=until)
    return row


def _cash_binding(provider, venue, expected):
    if provider == "KITE":
        if not providers.configured(venue):
            raise SourceError("LOGIN_REQUIRED")
        binding = providers.identity(venue)
    else:
        token = providers.env("UPSTOX_ACCESS_TOKEN")
        if not token:
            raise SourceError("LOGIN_REQUIRED")
        binding = digest(["UPSTOX", token])
    source_id = digest([provider, venue, binding])
    if expected is not None and source_id != expected:
        raise SourceError("BINDING_CHANGED")
    return source_id


async def _authorize(before_read):
    if before_read is not None:
        try:
            await before_read()
        except HTTPException as exc:
            if exc.status_code == 409:
                raise SourceError("SOURCE_UNAVAILABLE") from None
            raise


async def _packets(items, provider, venue, source_id, before_read):
    if provider == "UPSTOX":
        assets = [sources.Stock(venue=venue, symbol=r["symbol"], isin=r["isin"]) for r in items]
        while True:
            await _authorize(before_read)
            _cash_binding(provider, venue, source_id)
            # market_quotes checks both response instrument_token and display symbol.
            rows = await sources.market_quotes(assets)
            if sorted(r["symbol"] for r in rows) != sorted(a.symbol for a in assets):
                raise SourceError("UNVERIFIED_MAPPING")
            yield rows
            await asyncio.sleep(2)
    else:
        spec = Selection(venue=venue, symbols=[r["symbol"] for r in items])
        async with providers.client(venue) as connection:
            await _authorize(before_read)
            _cash_binding(provider, venue, source_id)
            lookup = await providers.instruments(connection, spec.symbols, venue)
            for item in items:
                if lookup.get(item["symbol"]) != (int(item["provider_symbol"]), item["tick_size"]):
                    raise SourceError("UNVERIFIED_MAPPING")
            await _authorize(before_read)
            _cash_binding(provider, venue, source_id)
            async with aclosing(stream.kite(connection, spec, lookup)) as feed:
                async for rows in feed:
                    if rows:
                        yield rows


def _cash_row(entry, row, source_id, ordinal, started, now):
    receipt, observed = row["received"], row["observed"]
    if not _integer(receipt) or not _integer(observed) or receipt > now:
        raise SourceError("CLOCK_DISCONTINUITY")
    gap = None
    if observed < started:
        gap = "BEFORE_START"
    elif observed > receipt:
        gap = "FUTURE"
    elif receipt - observed > 10_000:
        gap = "STALE"
    elif row["quality"] != "OBSERVED":
        gap = row["quality"] if row["quality"] in ("FUTURE", "NO_BOOK", "STALE") else "UNAVAILABLE"
    elif not (_integer(row["bid"]) and _integer(row["ask"]) and 0 < row["bid"] <= row["ask"] <= 10**12):
        gap = "NO_BOOK"
    elif row["bid"] % entry["tick_size"] or row["ask"] % entry["tick_size"]:
        gap = "OFF_TICK"
    extra = {k: row[k] for k in ("volume", "last", "buy_qty", "sell_qty") if row.get(k) is not None}
    if any(not _integer(v) for v in extra.values()) or extra.get("last", 0) > 10**12:
        gap = "INVALID_TICK"
    if gap:
        return _gap(entry, source_id, observed, receipt, gap)
    return dict(identity=entry["identity"], source_id=source_id, observed_ms=observed, received_ms=receipt,
                ordinal=ordinal, bid=row["bid"], ask=row["ask"], kind="QUOTE", **extra)


async def _cash(items, provider, venue, cursor, started, expected, before_read):
    pinned = _cash_binding(provider, venue, expected)
    entries = {i["symbol"]: i for i in items}
    mode = "KITE_FULL" if provider == "KITE" else "UPSTOX_SNAPSHOT"
    resumed = cursor > started or expected is not None
    last_receipt = None
    coverage = {symbol: cursor for symbol in entries}
    waiting = set(entries)
    async with aclosing(_packets(items, provider, venue, pinned, before_read)) as packets:
        async for raw in packets:
            _cash_binding(provider, venue, pinned)
            if not raw or len(raw) + len(items) > MAX_ROWS:
                raise SourceError("SOURCE_CAPACITY")
            now = providers.now()
            if now == cursor:
                await asyncio.sleep(.002)
                now = providers.now()
            if now <= cursor:
                raise SourceError("CLOCK_DISCONTINUITY")
            if provider == "KITE" and any(r.get("mode") == "KITE_RECONNECT" for r in raw):
                # Exit before the legacy generator's REST fallback can run.
                yield now, [_gap(item, pinned, cursor, now, "RECONNECT", now) for item in items]
                raise SourceError("SOURCE_UNAVAILABLE")
            rows, seen, first_batch = [], set(), last_receipt is None
            for serial, row in enumerate(raw):
                if row["symbol"] not in entries or row.get("mode") != mode:
                    raise SourceError("UNVERIFIED_MAPPING")
                receipt = row["received"]
                if not _integer(receipt) or receipt < started or (last_receipt is not None and receipt < last_receipt):
                    raise SourceError("CLOCK_DISCONTINUITY")
                # Kite has second precision and no exchange sequence. Preserve every
                # packet occurrence in receipt order. Upstox is a sampled book,
                # so another poll of the same source timestamp is a repeat/revision.
                last_receipt = receipt
                # Reserve a disjoint ordinal range per durable batch cursor.
                # A reconnect can occur in the very same receipt millisecond.
                ordinal = (cursor - started) * MAX_ROWS + serial if provider == "KITE" else 0
                if not _integer(ordinal):
                    raise SourceError("SOURCE_CAPACITY")
                symbol = row["symbol"]
                if symbol in waiting:
                    waiting.remove(symbol)
                    if receipt < coverage[symbol]:
                        raise SourceError("CLOCK_DISCONTINUITY")
                    if resumed or receipt > coverage[symbol]:
                        reason = "RECONNECT" if resumed else "INITIAL_WAIT"
                        rows.append(_gap(entries[symbol], pinned, coverage[symbol], receipt, reason, receipt))
                elif receipt > coverage[symbol] + 10_000:
                    rows.append(_gap(entries[symbol], pinned, coverage[symbol], receipt, "SYMBOL_SILENCE", receipt))
                seen.add(symbol)
                coverage[symbol] = receipt
                rows.append(_cash_row(entries[symbol], row, pinned, ordinal, started, now))
            for symbol in entries:
                if symbol not in seen and (first_batch or now > coverage[symbol] + 10_000):
                    rows.append(_gap(entries[symbol], pinned, coverage[symbol], now, "SYMBOL_SILENCE", now))
                    coverage[symbol] = now
            yield now, rows
            cursor = now
    raise SourceError("SOURCE_UNAVAILABLE")


def _ticks(items, ticks, pinned, left, cursor, until, now):
    lookup = {i["provider_symbol"]: i for i in items}
    position = {alias: rank for rank, alias in enumerate(lookup)}
    fresh, rows = set(), []
    for tick in sorted(ticks, key=lambda t: (t.received_utc_ms, t.market_utc_ms,
                                              position.get(t.symbol, len(items)), t.ordinal)):
        item = lookup.get(tick.symbol)
        if not item:
            raise SourceError("UNVERIFIED_MAPPING")
        stamp, receipt = tick.market_utc_ms, tick.received_utc_ms
        if not (_integer(stamp) and _integer(receipt) and left <= stamp < until and stamp <= receipt <= now):
            raise SourceError("CLOCK_DISCONTINUITY")
        if not all(_integer(v) for v in (tick.ordinal, tick.broker_ms, tick.volume, tick.flags)):
            raise SourceError("INVALID_TICK")
        try:
            bid, ask, last = (units(p, item["scale"], zero=True) for p in (tick.bid, tick.ask, tick.last))
        except HTTPException:
            raise SourceError("INVALID_TICK") from None
        if not 0 < bid <= ask or bid % item["tick_size"] or ask % item["tick_size"]:
            raise SourceError("INVALID_TICK")
        rows.append(dict(identity=item["identity"], source_id=pinned, observed_ms=stamp, received_ms=receipt,
                         ordinal=tick.ordinal, kind="QUOTE", bid=bid, ask=ask, last=last,
                         volume=tick.volume, broker_ms=tick.broker_ms, flags=tick.flags))
        if stamp >= cursor:
            fresh.add(item["identity"])
    for item in items:
        if item["identity"] not in fresh:
            rows.append(_gap(item, pinned, cursor, now, "NO_TICKS", until))
    return rows


async def _terminal(items, cursor, started, expected, before_read):
    feed = None
    while True:
        now = providers.now()
        if now == cursor:
            await asyncio.sleep(1)
            now = providers.now()
        if now <= cursor:
            raise SourceError("CLOCK_DISCONTINUITY")
        until = min(now, cursor + tick_history.WINDOW_MS)
        # Short MT5 polls can see a quiet interval before delayed history arrives.
        # Re-read ten seconds at the live edge. Keep the normal overlap on
        # catch-up reads and never request more than WINDOW_MS + OVERLAP_MS.
        overlap = max(tick_history.OVERLAP_MS, 10_000 - (until - cursor))
        left = max(started, cursor - overlap)
        while True:
            try:
                await _authorize(before_read)
                actual, ticks = await stream_ticks.read(items, left, until, feed, expected,
                                                       after_wait=lambda: _authorize(before_read))
                if actual not in tick_history.SESSION_ZONES:
                    raise SourceError("UNVERIFIED_CLOCK")
                source_id = digest(["MT5", actual])
                if expected is not None and expected != source_id:
                    raise SourceError("BINDING_CHANGED")
                feed, expected = actual, source_id
                rows = _ticks(items, ticks, source_id, left, cursor, until, providers.now())
                if len(rows) <= MAX_ROWS:
                    break
            except tick_history.RequestLimit:
                pass
            # MT5 rounds requests to whole seconds. Keep the full overlap and
            # halve only the unread seconds. Never truncate a group of ties.
            seconds = (until + 999) // 1000 - cursor // 1000
            if seconds <= 1:
                raise SourceError("SOURCE_CAPACITY")
            until = (cursor // 1000 + seconds // 2) * 1000
        yield until, rows
        cursor = until
        await asyncio.sleep(.05 if until < now else 1)


async def batches(items, cursor, started_ms, *, expected_source=None, before_read=None):
    """Yield exclusive UTC millisecond watermarks and ordered, fixed-point research observations."""
    try:
        if supervisor_lock.managed():
            raise SourceError("INTERACTIVE_REQUIRED")
        if not _integer(cursor) or not _integer(started_ms) or (cursor and started_ms > cursor):
            raise SourceError("INVALID_SCOPE")
        cursor = cursor or started_ms
        provider, venue = _scope(items)
        source = (_terminal(items, cursor, started_ms, expected_source, before_read) if provider == "MT5"
                  else _cash(items, provider, venue, cursor, started_ms, expected_source, before_read))
        async with aclosing(source) as adapter:
            async for batch in adapter:
                yield batch
    except SourceError:
        raise
    except recording_source.FeedChanged:
        raise SourceError("BINDING_CHANGED") from None
    except tick_history.TickIntegrityError as exc:
        raise SourceError(str(exc) if str(exc) in TICK_ERRORS else "INVALID_TICK") from None
    except HTTPException as exc:
        code = {401: "LOGIN_REQUIRED", 403: "LOGIN_REQUIRED", 409: "UNVERIFIED_MAPPING",
                422: "UNVERIFIED_MAPPING", 429: "RATE_LIMITED"}.get(exc.status_code, "SOURCE_UNAVAILABLE")
        raise SourceError(code) from None
    except TimeoutError:
        raise SourceError("SOURCE_TIMEOUT") from None
    except Exception:
        raise SourceError("SOURCE_UNAVAILABLE") from None
