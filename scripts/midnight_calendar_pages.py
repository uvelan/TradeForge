"""Read unfiltered, archived Forex Factory calendar pages without running page scripts."""
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
import gzip
import json
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from lxml import html


CURRENCIES = set("AUD CAD CHF CNY EUR GBP JPY NZD USD".split())
FILTERS = {c.lower() for c in CURRENCIES} | set(
    "high medium low holiday growth inflation employment centralbank bonds housing sentiment pmi speeches misc".split()
)
DAY = timedelta(days=1)


def require(ok, reason):
    if not ok:
        raise ValueError("Calendar page: " + reason)


def one(items):
    require(len(items) == 1, "missing or repeated field")
    return items[0]


def dates(first, last):
    start, end = (datetime.strptime(s, "%B %d, %Y").date() for s in (first, last))
    require(start.weekday() == 6 and end == start + 6 * DAY, "not a Sunday through Saturday week")
    return [start + i * DAY for i in range(7)]


def event(day, clock, zone, country, title, impact):
    require(country in CURRENCIES | {"All"} and title.strip(), "unrecognized event")
    date_range = re.fullmatch(r"\d{1,2}(?:st|nd|rd|th)-\d{1,2}(?:st|nd|rd|th)", clock)
    require(not date_range or impact != "High", "ambiguous high-impact date range")
    unknown = bool(clock in {"Tentative", "All Day"} or date_range or re.fullmatch(r"Day \d+", clock))
    if unknown:
        # Use the printed date for the untimed-day veto, never a placeholder timestamp.
        at = datetime.combine(day, datetime.min.time(), UTC)
    else:
        hour = datetime.strptime(clock.lower(), "%I:%M%p").time()
        local = datetime.combine(day, hour, zone)
        require(local.utcoffset() == local.replace(fold=1).utcoffset(), "ambiguous wall clock")
        at = local.astimezone(UTC)
    return country, title.strip(), impact, at, unknown


def legacy(doc, zone):
    fields = doc.xpath('//input[starts-with(@name, "flex[Calendar_mainCal]")]')
    checks = [f for f in fields if f.get("type") == "checkbox"]
    require({f.get("value") for f in checks} == FILTERS and all("checked" in f.attrib for f in checks),
            "incomplete event, impact or currency selection")
    days = dates(*(one([f.get("value") for f in fields if f.get("name").endswith(k)])
                   for k in ("[begindate]", "[enddate]")))
    rows, seen, headings = [], set(), []
    clock = None
    for tr in doc.xpath('//tr[contains(@class, "calendar__row")]'):
        flags = tr.get("class").split()
        if "calendar__row--day-breaker" in flags:
            day = days[len(headings)]
            expected = day.strftime("%a%b") + str(day.day)
            require("".join(tr.text_content().split()) == expected, "wrong day heading")
            headings.append(day)
            clock = None
            continue
        if "calendar__expand" in flags or "noevent" in flags:
            continue
        ident = tr.get("data-eventid", "")
        require(headings and ident.isdigit() and ident not in seen, "unexpected or duplicate event row")
        seen.add(ident)
        def cell(cls):
            return one(tr.find_class("calendar__" + cls))
        shown = cell("time").text_content().strip()
        if shown:
            clock = shown
        else:
            require(clock and "nogrid" in flags, "unresolved shared time")
        impact = one(re.findall(r"calendar__impact--([a-z]+)", cell("impact").get("class"))).title()
        rows.append(event(day, clock, zone, cell("currency").text_content().strip(),
                          cell("event-title").text_content(), impact))
    require(headings == days and {i for i in doc.xpath("//tr/@data-eventid") if i} == seen, "truncated week or mismatched event IDs")
    return days[0], rows


def modern(doc, text, zone):
    # Decode only JSON literals. Never evaluate JavaScript from the archive.
    def literal(pattern):
        copies = [json.JSONDecoder().raw_decode(text[m.end():])[0] for m in re.finditer(pattern, text)]
        require(copies and all(v == copies[0] for v in copies), "missing or conflicting component data")
        return copies[0]
    settings = literal(r"\bsettings:\s*(?=\{\"begin_date\")")
    for field, allowed in (("impacts", [0, 1, 2, 3]), ("currencies", list(range(1, 10))),
                           ("event_types", [1, 2, 3, 4, 5, 7, 8, 9, 10, 11])):
        require(sorted(settings[field]) == allowed, "incomplete " + field)
    days = dates(settings["begin_date"], settings["end_date"])
    groups = literal(r"\bdays:\s*(?=\[\{)")
    rows, ids = [], []
    for day, group in zip(days, groups, strict=True):
        require(datetime.fromtimestamp(group["dateline"], zone).date() == day, "incorrect group date")
        for item in group["events"]:
            ids.append(str(item["id"]))
            impact = item["impactTitle"].removesuffix(" Impact Expected")
            clock = item["timeLabel"]
            # Delayed releases sometimes show their reference month instead of a clock.
            # Never use the embedded placeholder timestamp to time a masked event.
            if item.get("timeMasked") is True and re.fullmatch(
                    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) Data", clock):
                require(impact != "High", "ambiguous high-impact release month")
                clock = "Tentative"
            row = event(day, clock, zone, item["currency"], item["name"], impact)
            require(row[-1] or (not item.get("timeMasked") and row[3].timestamp() == item["dateline"]),
                    "inconsistent event time")
            rows.append(row)
    require(len(ids) == len(set(ids)), "duplicate event ID")
    rendered = doc.xpath("//tr/@data-event-id")
    if rendered:
        require(sorted(ids) == sorted(rendered), "event list and rendered rows disagree")
    else:
        # Early structured pages used a day timestamp on rows instead of event IDs.
        expected = [(str(g["dateline"]), e["currency"], e["name"], e["impactClass"])
                    for g in groups for e in g["events"]]
        visible = []
        day_stamp = None
        for tr in doc.xpath('//tr[contains(@class, "calendar__row")]'):
            if "calendar__row--day-breaker" in tr.get("class", ""):
                day_stamp = None
                continue
            if "calendar__row--no-event" in tr.get("class", ""):
                continue
            day_stamp = tr.get("data-day-dateline", day_stamp)
            currency = one(tr.find_class("calendar__currency")).text_content().strip()
            title = one(tr.find_class("calendar__event-title")).text_content().strip()
            icon = one(one(tr.find_class("calendar__impact")).xpath("./span/@class"))
            visible.append((day_stamp, currency, title,
                            one([x for x in icon.split() if x.startswith("icon--ff-impact-")])))
        require(visible == expected, "event list and rendered days disagree")
    return days[0], rows


def parse_page(raw, record):
    url = urlsplit(record["url"])
    require(url.scheme == "https" and url.netloc == "www.forexfactory.com"
            and url.path.rstrip("/") == "/calendar" and (not url.query or re.fullmatch(
                r"week=(?:this|next|[a-z]{3}\d{1,2}\.\d{4})", url.query)), "not a weekly vendor page")
    captured = datetime.strptime(record["captured"], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    require(parsedate_to_datetime(record["memento"]) == captured, "capture time mismatch")
    text = (gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw).decode("utf-8")
    require("</html>" in text and "</table>" in text, "truncated document")
    doc = html.fromstring(text)
    require(one(doc.find_class("calendar__print-filters")).text_content().strip() == "Off", "filters enabled")
    label = one(re.findall(r"Calendar Time Zone: ([^<]+)", text))
    if label == "GMT -5 (DST Off)":
        zone = ZoneInfo("Etc/GMT+5")  # IANA fixed offset for GMT -5, no DST.
    else:
        name, offset = one(re.findall(r"^(America/(?:New York|Los Angeles|Chicago|Denver)) \(GMT (-?\d+)\)$", label))
        zone = ZoneInfo(name.replace(" ", "_"))
        require(captured.astimezone(zone).utcoffset() == timedelta(hours=int(offset)), "zone offset mismatch")
    week, rows = modern(doc, text, zone) if "calendarComponentStates" in text else legacy(doc, zone)
    require(week - 7 * DAY <= captured.astimezone(zone).date() < week + 7 * DAY, "stale or unrelated week")
    return week, rows, str(zone)
