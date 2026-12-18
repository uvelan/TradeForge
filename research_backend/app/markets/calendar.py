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
    2025: ("CMTR65587", "02-26 03-14 03-31 04-10 04-14 04-18 05-01 08-15 08-27 10-02 10-21 10-22 11-05 12-25"),
    2026: ("CMTR71775", "01-26 03-03 03-26 03-31 04-03 04-14 05-01 05-28 06-26 09-14 10-02 10-20 11-10 11-24 12-25"),
}


# Dated normal-market notices supersede the original annual schedule. Other
# exchanges and settlement calendars must supply independent evidence.
NSE_NOTICES = {
    "2025-02-01": dict(closed=False, reference="CMTR65729"),
    "2025-10-21": dict(closed=False, reference="CMTR70319", start="13:45", end="14:45"),
    "2026-01-15": dict(closed=True, reference="CMTR72260"),
    "2026-02-01": dict(closed=False, reference="CMTR72349"),
    # CMTR71775 announces a session but does not specify its hours.
    "2026-11-08": None,
}


def schedule(venue, day):
    suffix=venue+"/"+day.isoformat()
    row=db.one("""SELECT payload FROM desk_policy WHERE key IN (?,?)
                  ORDER BY key DESC LIMIT 1""",("day/"+suffix,"auto-day/"+suffix))
    return resolve_schedule(venue,day,row)


def resolve_schedule(venue, day, row):
    """Resolve the winning override from a caller-owned calendar snapshot."""
    if row:
        item=Override.model_validate_json(row["payload"])
        check(item.venue==venue and item.day==day.isoformat(),"Calendar identity mismatch",409)
        return item
    if venue!="NSE" or day.year not in ANNUAL:
        return None
    if day.isoformat() in NSE_NOTICES:
        notice = NSE_NOTICES[day.isoformat()]
        return Override(venue=venue, day=day.isoformat(), **notice) if notice else None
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
    start, end = bounds(venue, now.date())
    check(start <= now < end - timedelta(minutes=0 if closing else 15),
          "Outside the configured exchange window", 409)
