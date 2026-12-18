"""Session boundaries from explicit exchange calendars and IANA New York time."""
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .indicator_coverage import MarketSchedule, open_intervals
from .markets import archive_coverage, calendar
from .markets.contracts import IST

NY = ZoneInfo("America/New_York")
DAY = timedelta(days=1)


def millis(moment):
    if moment.utcoffset() is None:
        raise ValueError("Use a timezone-aware clock")
    return int(moment.timestamp() * 1000)


def market(conn, venue, now):
    """Next boundary means the next close or opening, never a trading permission."""
    stamp = millis(now)
    if venue == "FX":
        start = stamp // 1000
        spans = open_intervals(start, start + 8 * 86400, MarketSchedule(kind="forex_weekly"))
        if spans:
            a, b = spans[0]
            return dict(state="OPEN" if a <= start else "CLOSED",
                        reason="New York 17:00 weekly schedule only",
                        next_ms=(b if a <= start else a) * 1000)
    elif venue in ("NSE", "BSE"):
        today = now.astimezone(IST).date()
        days = [today + i * DAY for i in range(32)]
        for day, rule in archive_coverage._calendar(conn, venue, days).items():
            if not rule:
                if day == today:
                    break
                return dict(state="CLOSED", reason="Next exchange session unverified", next_ms=None)
            if not rule.closed:
                for a, b in calendar.schedule_segments(rule, day):
                    if a <= stamp < b:
                        return dict(state="OPEN", reason="Within exchange hours", next_ms=b)
                    if stamp < a:
                        return dict(state="CLOSED", reason="Outside exchange hours", next_ms=a)
        else:
            return dict(state="CLOSED", reason="No known upcoming session", next_ms=None)
    return dict(state="UNKNOWN", reason="Calendar unavailable", next_ms=None)


def midnight(now):
    """One review per completed New York weekday, even after a weekend restart."""
    stamp = millis(now)
    local = now.astimezone(NY)
    day = local.date()
    at = time(5, 5)
    if stamp < millis(datetime.combine(day, at, NY)):
        day -= DAY
    while day.weekday() >= 5:
        day -= DAY
    following = day + DAY
    while following.weekday() >= 5:
        following += DAY
    return str(day), millis(datetime.combine(day, at, NY)), millis(datetime.combine(following, at, NY))


def india(conn, spec, now):
    """Yield today's research slots. Late starts never recreate an opening decision."""
    from .markets.automation import windows

    day = now.astimezone(IST).date()
    rule = archive_coverage._calendar(conn, spec.venue, [day])[day]
    if not rule or rule.closed:
        return rule, []
    phases = [(phase, millis(start), millis(end)) for phase, start, end in windows(rule)
              if phase != "OPEN_REVIEW" or spec.post_open]
    if spec.learning_review:
        start = max(time(18), time.fromisoformat(rule.end))
        phases.append(("REVIEW", millis(datetime.combine(day, start, IST)),
                       millis(datetime.combine(day + DAY, time(), IST))))
    return rule, phases
