"""Coverage of UTC reference periods under explicitly declared market hours."""
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, model_validator

DAY = 86400
WEEK = DAY * 7
# Full broker-local closures verified against EURUSD D1 and H1 on MetaQuotes-Demo.
METAQUOTES_EURUSD_CLOSURES = (date(2025, 1, 1), date(2025, 12, 25), date(2026, 1, 1))


class MarketSchedule(BaseModel):
    kind: Literal["continuous", "forex_weekly", "broker_weekdays", "unknown"]
    holiday_calendar: Literal["metaquotes_demo_eurusd"] | None = Field(default=None, exclude_if=lambda value: value is None)
    timezone: str = Field(default="America/New_York", max_length=64)
    sunday_open: str = Field(default="17:00", pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    friday_close: str = Field(default="17:00", pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")

    @model_validator(mode="after")
    def validate_timezone(self):
        if self.holiday_calendar and (self.kind != "broker_weekdays" or self.timezone != "Europe/Helsinki"):
            raise ValueError("The MetaQuotes-Demo EURUSD calendar uses Helsinki broker weekdays")
        if self.kind in {"forex_weekly", "broker_weekdays"}:
            try:
                ZoneInfo(self.timezone)
            except (ValueError, ZoneInfoNotFoundError) as error:
                raise ValueError("Unknown IANA market timezone") from error
        return self


def period_start(timestamp: int, length: int) -> int:
    offset = 3 * DAY if length == WEEK else 0  # Unix epoch was Thursday.
    return (timestamp + offset) // length * length - offset


def open_intervals(start: int, end: int, schedule: MarketSchedule):
    if schedule.kind == "continuous":
        return [(start, end)]
    if schedule.kind == "unknown":
        return None
    zone = ZoneInfo(schedule.timezone)
    day = datetime.fromtimestamp(start, zone).date() - timedelta(days=7)
    sunday = day - timedelta(days=(day.weekday() + 1) % 7)
    intervals = []
    while datetime.combine(sunday, time(), zone).timestamp() < end:
        bounds = []
        boundaries = ((sunday, schedule.sunday_open), (sunday + timedelta(days=5), schedule.friday_close))
        if schedule.kind == "broker_weekdays":
            boundaries = ((sunday + timedelta(days=1), "00:00"), (sunday + timedelta(days=6), "00:00"))
        for date, clock in boundaries:
            local = datetime.combine(date, time.fromisoformat(clock))
            candidates = {int(local.replace(tzinfo=zone, fold=fold).timestamp()) for fold in (0, 1)}
            valid = {stamp for stamp in candidates
                     if (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=stamp)).astimezone(zone).replace(tzinfo=None) == local}
            if len(valid) != 1:
                return None
            bounds.append(valid.pop())
        left, right = max(start, bounds[0]), min(end, bounds[1])
        if schedule.holiday_calendar:
            for holiday in METAQUOTES_EURUSD_CLOSURES:
                if not sunday < holiday < sunday + timedelta(days=6):
                    continue
                holiday_start = int(datetime.combine(holiday, time(), zone).timestamp())
                holiday_end = int(datetime.combine(holiday + timedelta(days=1), time(), zone).timestamp())
                if left < holiday_end and holiday_start < right:
                    if left < holiday_start:
                        intervals.append((left, holiday_start))
                    left = holiday_end
        if left < right:
            intervals.append((left, right))
        sunday += timedelta(days=7)
    return intervals


def replay_availability(bar, step):
    """Saved charts use nominal close when the source supplied no availability instant."""
    value = bar.get("available_at")
    return bar["time"] + step if value is None else value


def candle_closed(bar):
    closed = bar.get("closed", True)
    if type(closed) is not bool:
        raise ValueError("Invalid archived closed status: expected a boolean or omitted field")
    return closed


def closed_candle_receipt(bar, step):
    candle_closed(bar)
    available = replay_availability(bar, step)
    if type(available) is not int or available < bar["time"] + step:
        raise ValueError("Replay availability precedes candle close or has an invalid timestamp")
    return available


def same_archived_candle(left: dict, right: dict) -> bool:
    """Compare validated rows using only the writer's optional field defaults.

    Arrow fills absent fields when another row supplies them. Compare with
    those defaults without altering stored rows or modeling a supplied receipt.
    """
    if left is right or left == right:
        return True
    defaults = {"closed": True, "available_at": None}
    return (defaults | left) == (defaults | right)


def aggregate_ohlc(bars):
    """OHLC of chronologically ordered, nonempty child bars on one price basis."""
    return {"open": bars[0].open, "high": max(bar.high for bar in bars),
            "low": min(bar.low for bar in bars), "close": bars[-1].close}


def inspect_window(start, end, step, observations, schedule, cutoff):
    intervals = open_intervals(start, end, schedule)
    expected = None
    status = "UNKNOWN_SCHEDULE"
    if intervals is not None:
        if any(left % step or right % step for left, right in intervals):
            status = "UNALIGNED_MARKET_BOUNDARY"
        else:
            expected = sum((right-left)//step for left, right in intervals)
            if any(bar.time % step or not any(left <= bar.time < right for left, right in intervals)
                   for bar, _ in observations):
                status = "SCHEDULE_MISMATCH"
            elif not expected:
                status = "MARKET_CLOSED"
            elif not observations:
                status = "REFERENCE_ABSENT"
            elif len(observations) != expected:
                status = "MISSING_OPEN_CANDLES"
            elif end > cutoff:
                status = "PERIOD_OPEN"
            else:
                status = "COMPLETE"
    available = max([end, *(instant for _, instant in observations)]) if status == "COMPLETE" else None
    return {"status": status, "reference_start": start, "reference_end": end,
            "expected_candles": expected,
            "observed_candles": len(observations), "available_at": available,
            "scheduled_closed_seconds": None if intervals is None else end-start-sum(b-a for a,b in intervals),
            "candidate_high": max((bar.high for bar, _ in observations), default=None),
            "candidate_low": min((bar.low for bar, _ in observations), default=None)}


def previous_levels(rows, step, length, schedule, cutoff, context=None, *, on_reference=None):
    grouped = {}
    for bar, available in rows:
        grouped.setdefault(period_start(bar.time, length), []).append((bar, available))
    current = period_start(cutoff, length)
    coverage = {}
    series = {"High": [], "Low": []}
    for end in sorted({current, *grouped}):
        start = end - length
        historical = context is not None and end == current
        observed = context["rows"] if historical else grouped.get(start, [])
        report = inspect_window(start, end, step, observed, schedule, cutoff)
        if historical:
            report.update(context["evidence"])
        if on_reference is not None:
            on_reference(report, observed, historical)
        coverage[end] = report
        if report["status"] != "COMPLETE":
            continue
        for bar, available in grouped.get(end, []):
            if bar.time + step < report["available_at"]:
                continue
            for label, value in (("High", report["candidate_high"]), ("Low", report["candidate_low"])):
                series[label].append({"time": bar.time, "value": value, "available_at": available,
                                      "status": "confirmed", "reference_start": start,
                                      "reference_end": end})
    latest = coverage[current]
    latest["confirmation_status"] = ("confirmed" if latest["status"] == "COMPLETE" else
                                     "provisional" if latest["candidate_high"] is not None else "unavailable")
    warnings = [] if latest["status"] == "COMPLETE" else [latest["status"]]
    if latest["status"] != "COMPLETE" and not series["High"]:
        warnings.append("PREVIOUS_PERIOD_UNAVAILABLE")
    return series, warnings, latest
