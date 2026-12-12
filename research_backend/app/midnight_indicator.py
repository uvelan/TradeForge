"""New York midnight opening levels for closed chart candles."""
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from .market import MT5_DEMO_ZONE
from .midnight_market import NY
from .mt5_session_clock import session_utc_open


DEMO_FEED = "mt5:MetaQuotes-Demo"
# import_mt5 persists broker bars under this feed-derived archive ID.
DEMO_ARCHIVE = "mt5-" + sha256(DEMO_FEED.encode()).hexdigest()[:12]


def live_chart_rows(candles, step, cutoff):
    """Keep chart x coordinates in broker time, but admit completed bars by UTC."""
    previous = None
    for bar in candles:
        if not bar.closed:
            continue
        instant = session_utc_open(bar.time, step, MT5_DEMO_ZONE)
        if instant is None:
            continue
        seen = max(instant + step, bar.available_at or 0)
        if seen <= cutoff:
            if previous is not None and bar.time < previous + step:
                raise ValueError("Candles must be ordered and cannot duplicate or overlap")
            yield bar, seen
            previous = bar.time


def midnight_series(request, rows, step, loader):
    points, warnings = [], set()
    series = {"NY midnight open": points}
    broker = request.source in {"MT5", "MT5_SAVED"}
    if broker and request.feed_id != (DEMO_FEED if request.source == "MT5" else DEMO_ARCHIVE):
        return series, ["UNVERIFIED_BROKER_CLOCK"], {}
    if request.source == "MT5" and not request.frozen:
        rows = live_chart_rows(request.candles, step, request.cutoff)

    def boundary(day):
        local = datetime.combine(day, datetime.min.time(), NY)
        if broker:
            # The terminal chart uses raw broker wall-clock epochs for its x axis.
            local = local.astimezone(MT5_DEMO_ZONE).replace(tzinfo=UTC)
        return int(local.timestamp())

    start = end = None
    anchor = None
    reference = {}
    for i, (bar, available) in enumerate(rows):
        if end is None or bar.time >= end:
            day = datetime.fromtimestamp(bar.time, UTC).date()
            if bar.time < boundary(day):
                day -= timedelta(days=1)
            start, end = boundary(day), boundary(day + timedelta(days=1))
            anchor = None
            if bar.time == start:
                anchor = bar.open, available
            elif i == 0 and start >= 0 and loader and request.load_reference:
                # Only the leading partial day can have an anchor outside the supplied window.
                options = {"time_domain": "mt5_broker_label"} if request.source == "MT5" and not request.frozen else {}
                history = loader(request, start, start + step, step, **options)
                info = history["evidence"]
                if info.get("status"):
                    warnings.add(info["status"])
                else:
                    for opening, seen in history["rows"]:
                        if opening.time == start and opening.closed and seen <= request.cutoff:
                            anchor = opening.open, seen
                            reference = dict(start=start, price=opening.open, available_at=seen,
                                             authority=info["context_authority"],
                                             partitions=info.get("context_partitions", []))
                            break
            if anchor is None:
                warnings.add("MISSING_NEW_YORK_MIDNIGHT_CANDLE")
        if anchor is not None:
            points.append(dict(time=bar.time, value=anchor[0], available_at=max(available, anchor[1]),
                               reference_start=start, status="confirmed"))
    return series, sorted(warnings), reference
