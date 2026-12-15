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
    reference: str = Field(min_length=4, max_length=300)

    @model_validator(mode="after")
    def dates(self):
        if date.fromisoformat(self.day).isoformat() != self.day:
            raise ValueError("Use YYYY-MM-DD")
        if any(time.fromisoformat(x).strftime("%H:%M") != x for x in (self.start, self.end)):
            raise ValueError("Use 24-hour HH:MM in IST")
        if self.start >= self.end:
            raise ValueError("Close must follow open")
        return self


def save(change):
    with db.transaction() as conn:
        conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",
                     ("day/" + change.venue + "/" + change.day, canonical(change.model_dump())))
    return change


def bounds(venue, day):
    row = db.one("SELECT payload FROM desk_policy WHERE key=?", ("day/" + venue + "/" + day.isoformat(),))
    if not row:
        row = db.one("SELECT payload FROM desk_policy WHERE key=?", ("auto-day/" + venue + "/" + day.isoformat(),))
    if row:
        item = Override.model_validate_json(row["payload"])
        check(not item.closed, "Exchange closure recorded for this date")
        return tuple(datetime.combine(day, time.fromisoformat(h), IST) for h in (item.start, item.end))
    # NSE CMTR/71775 original published calendar. Local overrides take precedence.
    holidays = {"01-26","03-03","03-26","03-31","04-03","04-14","05-01","05-28",
                "06-26","09-14","10-02","10-20","11-10","11-24","12-25"}
    check(not (venue=="NSE" and day.year==2026 and day.strftime("%m-%d") in holidays),
          "NSE closure in annual schedule")
    check(day.weekday() < 5, "Weekend without a special session")
    return datetime.combine(day, time(9, 15), IST), datetime.combine(day, time(15, 30), IST)


def window(venue, closing=False):
    now = datetime.now(IST)
    start, end = bounds(venue, now.date())
    check(start <= now < end - timedelta(minutes=0 if closing else 15),
          "Outside the configured exchange window", 409)
