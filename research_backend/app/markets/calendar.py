"""Calendar overrides are explicit local market data, never inferred from missing trades."""

from datetime import date, datetime, time, timedelta
from typing import Literal

from pydantic import Field, model_validator

from .. import db
from .contracts import Input, IST, canonical, check


class Override(Input):
    venue: Literal["NSE", "BSE"]
    day: str
    closed: bool
    start: str = "09:15"
    end: str = "15:30"
    breaks: list[list[str]] = Field(default_factory=list,max_length=6)
    reference: str = Field(min_length=4, max_length=300)

    @model_validator(mode="after")
    def dates(self):
        if date.fromisoformat(self.day).isoformat() != self.day:
            raise ValueError("Use YYYY-MM-DD")
        if any(time.fromisoformat(x).strftime("%H:%M") != x for x in (self.start, self.end)):
            raise ValueError("Use 24-hour HH:MM in IST")
        if self.start >= self.end:
            raise ValueError("Close must follow open")
        previous=self.start
        for pair in self.breaks:
            if (len(pair)!=2 or any(time.fromisoformat(t).strftime("%H:%M")!=t for t in pair)
                    or not previous<pair[0]<pair[1]<self.end):
                raise ValueError("Provide ordered breaks strictly inside session hours")
            previous=pair[1]
        return self


def save(change):
    with db.transaction() as conn:
        conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",
                     ("day/" + change.venue + "/" + change.day, canonical(change.model_dump())))
    return change


# Original NSE capital-market circulars. Date-specific notices take precedence.
ANNUAL = {
    2022: ("CMTR50560", "01-26 03-01 03-18 04-14 04-15 05-03 08-09 08-15 08-31 10-05 10-24 10-26 11-08"),
    2023: ("CMTR54757", "01-26 03-07 03-30 04-04 04-07 04-14 05-01 06-28 08-15 09-19 10-02 10-24 11-14 11-27 12-25"),
    2024: ("CMTR59722", "01-26 03-08 03-25 03-29 04-11 04-17 05-01 06-17 07-17 08-15 10-02 11-01 11-15 12-25"),
    2025: ("CMTR65587", "02-26 03-14 03-31 04-10 04-14 04-18 05-01 08-15 08-27 10-02 10-21 10-22 11-05 12-25"),
    2026: ("CMTR71775", "01-26 03-03 03-26 03-31 04-03 04-14 05-01 05-28 06-26 09-14 10-02 10-20 11-10 11-24 12-25"),
}


# Dated normal-market notices supersede the original annual schedule. Other
# exchanges and settlement calendars must supply independent evidence.
# Both cash venues confirmed independently by dated Upstox market timings.
# Split sessions also need the announced break, absent from the API envelope.
CASH_SESSIONS = {
    "2022-10-24": dict(reference="CMTR54023", start="18:15", end="19:15"),
    "2023-11-12": dict(reference="CMTR59124", start="18:15", end="19:15"),
    "2024-01-20": dict(reference="MSD60340", start="09:15", end="15:30"),
    "2024-03-02": dict(reference="MSD60677", start="09:15", end="12:30", breaks=[["10:00", "11:30"]]),
    "2024-05-18": dict(reference="MSD61893", start="09:15", end="12:30", breaks=[["10:00", "11:30"]]),
    "2024-11-01": dict(reference="CMTR64628", start="18:00", end="19:00"),
    "2025-10-21": dict(reference="CMTR70319", start="13:45", end="14:45"),
    # Venue envelope only. CAS stocks stop continuous trading at 15:15.
    "2026-11-08": dict(reference="CMTR76941", start="14:20", end="15:30"),
}

NSE_NOTICES = {
    "2023-06-28": dict(closed=False, reference="CMTR57285"),
    "2023-06-29": dict(closed=True, reference="CMTR57285"),
    "2024-01-22": dict(closed=True, reference="CMTR60338"),
    "2024-05-20": dict(closed=True, reference="CMTR61518"),
    "2024-11-20": dict(closed=True, reference="CMTR64960"),
    "2025-02-01": dict(closed=False, reference="CMTR65729"),
    "2026-01-15": dict(closed=True, reference="CMTR72260"),
    "2026-02-01": dict(closed=False, reference="CMTR72349"),
}


def short_cash_session(day):
    """Only a full continuous session can supply the standard intraday grid."""
    hours = CASH_SESSIONS.get(day)
    return bool(hours and (hours["start"] != "09:15" or hours["end"] != "15:30" or hours.get("breaks")))


def upstox_hours(item):
    """Restore reviewed breaks omitted from a matching Upstox timing envelope."""
    notice = CASH_SESSIONS.get(item.day)
    if (notice and notice.get("breaks") and not item.closed and not item.breaks
            and item.reference == f"https://api.upstox.com/v2/market/timings/{item.day}"
            and (item.start, item.end) == (notice["start"], notice["end"])):
        return Override(**{**item.model_dump(), "breaks": notice["breaks"]})
    return item


def schedule(venue, day):
    with db.transaction() as conn:
        return snapshot_schedule(conn, venue, day)


def snapshot_schedule(conn, venue, day):
    """Use the caller's transaction, or only the built-in schedule without one."""
    suffix = venue + "/" + day.isoformat()
    row = None if conn is None else conn.execute(
        "SELECT key,payload FROM desk_policy WHERE key IN (?,?) ORDER BY key DESC LIMIT 1",
        ("day/" + suffix, "auto-day/" + suffix)).fetchone()
    return resolve_schedule(venue, day, row)


def resolve_schedule(venue, day, row):
    """Resolve the winning override from a caller-owned calendar snapshot."""
    if row:
        item=Override.model_validate_json(row["payload"])
        check(item.venue==venue and item.day==day.isoformat(),"Calendar identity mismatch",409)
        if row["key"].startswith("auto-day/"):
            return upstox_hours(item)
        return item
    if venue in ("NSE", "BSE") and day.isoformat() in CASH_SESSIONS:
        notice = CASH_SESSIONS[day.isoformat()].copy()
        if venue == "BSE":
            notice["reference"] = f"Upstox BSE /v2/market/timings/{day}"
        return Override(venue=venue, day=day.isoformat(), closed=False, **notice)
    if venue!="NSE" or day.year not in ANNUAL:
        return None
    if day.isoformat() in NSE_NOTICES:
        notice = NSE_NOTICES[day.isoformat()]
        return Override(venue=venue, day=day.isoformat(), **notice)
    reference,holidays=ANNUAL[day.year]
    return Override(venue=venue,day=day.isoformat(),reference=reference,
                    closed=day.weekday()>=5 or day.strftime("%m-%d") in holidays.split())


def previous_session(venue, day):
    for i in range(1,32):
        prior=day-timedelta(days=i)
        item=schedule(venue,prior)
        if item is None:
            return None
        if not item.closed:
            return prior
    return None


def _bounds(item, day):
    if item:
        check(not item.closed,"Exchange closure recorded for this date")
        return tuple(datetime.combine(day,time.fromisoformat(h),IST) for h in (item.start,item.end))
    # Historic import convention only. Never authority to schedule a market job.
    check(day.weekday()<5,"Weekend without a special session")
    return datetime.combine(day,time(9,15),IST),datetime.combine(day,time(15,30),IST)


def bounds(venue, day):
    return _bounds(schedule(venue,day),day)


def segments(venue,day):
    return schedule_segments(schedule(venue,day),day)


def schedule_segments(item,day):
    first,last=_bounds(item,day)
    times=[first]
    for pair in item.breaks if item else []:
        times.extend(datetime.combine(day,time.fromisoformat(t),IST) for t in pair)
    times.append(last)
    return [[int(a.timestamp()*1000),int(b.timestamp()*1000)] for a,b in zip(times[::2],times[1::2])]


def window(venue, closing=False):
    now = datetime.now(IST)
    item = schedule(venue, now.date())
    start, end = _bounds(item, now.date())
    paused = item and any(a <= now.strftime("%H:%M") < b for a, b in item.breaks)
    check(not paused and start <= now < end - timedelta(minutes=0 if closing else 15),
          "Outside the configured exchange window", 409)
