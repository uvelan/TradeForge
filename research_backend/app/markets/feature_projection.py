"""Integer M1 projection. Immutable occurrence replacements are local to the reader's prefix."""
from collections import defaultdict

from .contracts import check

MINUTE = 60_000
OVERLAP = 2_000
MAX_GAPS = 512


def require(ok):
    check(ok, "Inconsistent feature evidence", 409)


def minute(ms):
    return ms - ms % MINUTE


def sample(row, stamp):
    require(row["observed_ms"] <= row["received_ms"] <= stamp)
    return dict(quote_seq=row["seq"], published_ms=stamp, source_id=row.get("source_id"),
                **{k: row[k] for k in ("observed_ms", "received_ms", "ordinal", "bid", "ask")})


def gap(row, stamp):
    require(row["received_ms"] <= stamp)
    return dict(published_ms=stamp, **{k: row.get(k) for k in (
        "seq", "observed_ms", "received_ms", "reason", "start_ms", "end_ms")})


def _order(quote):
    return quote["observed_ms"], quote["ordinal"], quote["quote_seq"]


def split(rows, stamp, marks):
    changes, gaps = defaultdict(list), []
    for row in rows:
        identity = row["identity"]
        if row["kind"] == "GAP":
            # A successful history poll may find no ticks. This neither supplies
            # a quote nor implies a transport outage. Never synthesize a bar.
            if row["reason"] != "NO_TICKS":
                gaps.append((identity, gap(row, stamp)))
            continue
        quote = sample(row, stamp)
        if identity not in marks or _order(quote) > _order(marks[identity]):
            marks[identity] = quote
        changes[identity, minute(row["observed_ms"])].append([
            row["observed_ms"], row["ordinal"], row["seq"], row["bid"], row["ask"],
            row.get("previous_seq"), row["late"], bool(quote["source_id"])])
    return changes, gaps


def _revised(prior, batch):
    # Revisit only the affected minute when an extremum or opening/closing tick may disappear.
    latest = {}
    for group in (prior, batch):
        for tick in group:
            key = tuple(tick[:2])
            previous = latest.get(key)
            require(tick[5] == (previous[2] if previous else None))
            latest[key] = tick
    return latest.values()


def aggregate(start, source, batch, current, prior):
    """Ordinary and late additions update OHLC in constant space per touched minute."""
    revised = any(t[5] is not None for t in batch)
    if revised:
        batch = _revised(prior(), batch)
        current = None
    for observed, ordinal, _, bid, ask, _, late, bound in batch:
        require(minute(observed) == start and (not bound or source))
        # Never combine an anonymous historical feed and a later pinned feed.
        # Show the pinned subset but disqualify the whole mixed minute.
        key = [observed, ordinal]
        mixed = current and current["bound"] != bound
        if mixed:
            if not bound:
                current["source_id"] = None
                continue
            current = None
        if not current:
            current = dict(start_ms=start, end_ms=start+MINUTE, first=key, last=key,
                           bound=bound, source_id=source if bound and not mixed else None,
                           count=0, revised=revised, late=False)
        for side, price in (("bid", bid), ("ask", ask)):
            if side not in current:
                current[side] = dict(open=price, high=price, low=price, close=price)
            values = current[side]
            values["low"] = min(values["low"], price)
            values["high"] = max(values["high"], price)
            if key < current["first"]:
                values["open"] = price
            if key > current["last"]:
                values["close"] = price
        current.update(first=min(key, current["first"]), last=max(key, current["last"]),
                       count=current["count"]+1, late=current["late"] or late or revised)
    return current


def gap_range(item):
    if item["start_ms"] is not None:
        return item["start_ms"], item["end_ms"]
    # Invalid/future clock reports never advance market time. Cover the known receipt
    # as well as the claimed event time, bounded by the publication.
    observed = item["observed_ms"]
    received = item["received_ms"]
    return min(observed, received), received+1


def result(seq, cursor, quote, bars, gaps, at_ms, lower):
    if not quote:
        quote = dict(observed_ms=None, received_ms=None, published_ms=None, ordinal=None,
                     bid=None, ask=None, source_id=None, quote_seq=0)
    windows, last = [], None
    blocked = set()
    for item in gaps:
        last = item
        start, end = gap_range(item)
        if end > lower and start <= at_ms:
            windows.append(item)
            blocked.update(range(minute(max(lower, start)), min(at_ms+1, end), MINUTE))
    if last and last["seq"] > quote["quote_seq"] and (not windows or last != windows[-1]):
        windows.append(last)
    output = []
    for start, bar in sorted(bars.items()):
        if start < lower or start > at_ms:
            continue
        end = bar["end_ms"]
        reason = None
        if start in blocked:
            reason = "GAP"
        elif not bar["source_id"] or bar["source_id"] != quote["source_id"]:
            reason = "NO_SOURCE"
        elif quote["observed_ms"] < end:
            reason = "WAIT_QUOTE"
        elif min(cursor, at_ms) < end + OVERLAP:
            reason = "WAIT_OVERLAP"
        output.append(dict({k: v for k, v in bar.items() if k not in ("first", "last", "bound")},
                           gap=start in blocked, closed=not reason, reason=reason))
    return dict(**quote, seq=seq, cursor=cursor, bars=output, gaps=windows[-MAX_GAPS:],
                gaps_truncated=len(windows) > MAX_GAPS, last_gap=last,
                last_gap_seq=last["seq"] if last else 0)
