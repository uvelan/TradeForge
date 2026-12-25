"""Personal research catalog. Only the explicit prepare/sync commands can download data."""

import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

import httpx

IST = timezone(timedelta(hours=5, minutes=30))
INDIA = "aswinv90/indian-market-historical-data"
MEMBERS = "aditya-jha/nse-historical-membership"
GLOBAL = "VatsalSin/Stock-Market-Indices-Dataset"
GOLD = "datasets/gold-prices"
NSE_ARCHIVE = "sanoramv/Sector-Dashboard"
NSE_EOD = "Chaudharyrohit2506/nse-daily-ohlcv"
# These are kept as single-provider series. Never splice a renamed ticker or an EQ
# instrument onto a REIT series. No volume is supplied by this archive.
ADDITIONAL = {"BAGMANE", "BIRET", "EMBASSY", "HEGAM"}
PINS = {
    NSE_EOD: "c74045d4b6fff482f30b30a34f2e0508384afa08",
    NSE_ARCHIVE: "b1dbc6b3a3f2fdffbcf18b988bfda93a9082df8c",
    INDIA: "67693f00971660bbae3e16cda78e0699c13ca9f3",
    MEMBERS: "86933d1e37e31f71fa0879cb1bb18b6bd4236f68",
    GLOBAL: "799aaff3ead8aa935a1faad180d0dd5c06819d0a",
    GOLD: "fa0bfa2add4966067bf82499f24807c8bbb0d3d5",
}
NSE_RSS = "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml"
RBI = "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=62422"
FED = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
FILING_SYMBOLS = ("RELIANCE", "INFY", "HDFCBANK", "TCS", "ICICIBANK", "LT", "SBIN", "HINDUNILVR", "ITC", "AXISBANK")
GROUPS = ("equities", "benchmarks", "events")
SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(
 key TEXT PRIMARY KEY, url TEXT NOT NULL, hash TEXT NOT NULL, loaded TEXT NOT NULL,
 etag TEXT, rows INTEGER NOT NULL, rejected INTEGER NOT NULL, meta TEXT NOT NULL,
 data BLOB, checksum TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(
 source TEXT NOT NULL, day TEXT NOT NULL, symbol TEXT NOT NULL, category TEXT NOT NULL,
 title TEXT NOT NULL, published TEXT, link TEXT NOT NULL, PRIMARY KEY(source,day,symbol,category,title,link));
CREATE INDEX IF NOT EXISTS event_link ON events(source,link);
CREATE INDEX IF NOT EXISTS event_date ON events(day DESC, symbol);
CREATE INDEX IF NOT EXISTS event_stock ON events(symbol, day DESC);
CREATE TABLE IF NOT EXISTS failures(key TEXT PRIMARY KEY, error TEXT NOT NULL);
"""


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def dumps(value):
    return json.dumps(value, allow_nan=False, ensure_ascii=False, separators=(",", ":"))


def connect(profile, *, writing=False):
    path = profile / "public-history.sqlite3"
    uri = path.as_uri() + ("?mode=rwc" if writing else "?mode=ro")
    db = sqlite3.connect(uri, uri=True, timeout=20)
    db.row_factory = sqlite3.Row
    if writing:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
    return db


def read_blob(db, key):
    row = db.execute("SELECT data,checksum FROM sources WHERE key=?", (key,)).fetchone()
    if not row:
        return None
    if digest(row["data"]) != row["checksum"]:
        raise ValueError("Invalid local catalog checksum")
    return json.loads(zlib.decompress(row["data"]))


def fetch(client, url, etag=None, limit=12*1024*1024):
    headers = {"If-None-Match": etag} if etag else {}
    with client.stream("GET", url, headers=headers, timeout=8 if url == NSE_RSS else 25) as response:
        if response.status_code == 304 and etag:
            return None, etag
        response.raise_for_status()
        raw = bytearray()
        for chunk in response.iter_bytes(65536):
            if len(raw)+len(chunk) > limit:
                raise ValueError("Archive exceeds size limit")
            raw.extend(chunk)
    if not raw:
        raise ValueError("Empty source")
    return bytes(raw), response.headers.get("etag")


def csv_rows(raw):
    return csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True)


def universe(raw):
    stocks = {}
    for r in csv_rows(raw):
        symbol = r["symbol"]
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9&.-]{0,19}", symbol) or symbol in stocks:
            raise ValueError("Invalid or duplicate constituent")
        stocks[symbol] = r["company_name"].strip()
    if not 480 <= len(stocks) <= 520:
        raise ValueError("Unexpected NIFTY 500 snapshot size")
    return stocks


def periods(raw):
    result = {}
    for r in csv_rows(raw):
        if r["index_name"] != "Nifty 500":
            continue
        start = date.fromisoformat(r["valid_from"]).isoformat()
        end = date.fromisoformat(r["valid_to"]).isoformat() if r["valid_to"] else None
        result.setdefault(r["symbol"], []).append([start, end, r["source"]])
    if not result:
        raise ValueError("No membership intervals")
    return result


def parquet(raw, fields):
    import pyarrow.parquet as pq

    file = pq.ParquetFile(io.BytesIO(raw), thrift_string_size_limit=2_000_000,
                          thrift_container_size_limit=100000)
    if file.metadata.num_rows > 50000 or file.metadata.num_columns > 40:
        raise ValueError("Unexpected parquet dimensions")
    if not set(fields).issubset(file.schema_arrow.names):
        raise ValueError(f"Missing columns in {file.schema_arrow.names}")
    if sum(file.metadata.row_group(i).total_byte_size for i in range(file.num_row_groups)) > 32*1024*1024:
        raise ValueError("Oversized parquet payload")
    return file.read(columns=fields, use_threads=False).to_pylist()


def life_history(raw):
    for record in csv_rows(raw):
        if (record["symbol"], record["series"], record["isin"]) != ("ICICILIFE", "EQ", "INE726G01019"):
            raise ValueError("Unexpected security in ICICILIFE daily history")
        yield dict(Date=record["trade_date"], Open=record["open"], High=record["high"],
                   Low=record["low"], Close=record["close"], Volume=record["volume"])


def series(raw, kind):
    if kind in ("DEXINUS","DCOILWTICO"):
        rows=({"Date":r["observation_date"],"Price":r[kind]} for r in csv_rows(raw))
    elif kind == "archive":
        rows = (dict(Date=b["date"], Open=b["open"], High=b["high"], Low=b["low"],
                     Close=b["close"], Volume=None) for b in raw)
    elif kind == "life":
        rows = life_history(raw)
    elif kind == "world" or kind == "usd":
        rows = csv_rows(raw)
    elif kind == "inr":
        rows = parquet(raw, ["Date", "Gold_24K_10g"])
    else:
        rows = parquet(raw, ["Date", "Open", "High", "Low", "Close", "Volume"])
    accepted, rejected = {}, 0
    today = datetime.now(IST).date()
    for r in rows:
        try:
            label = str(r["Date"])[:10]
            day = date.fromisoformat(label + "-01" if kind == "usd" else label)
            if day > today or day.year < 1800:
                raise ValueError
            if kind in ("usd", "inr","DEXINUS","DCOILWTICO"):
                values = [float(r["Price" if kind != "inr" else "Gold_24K_10g"])]
            else:
                op, hi, lo, close = [float(r[f]) for f in ("Open", "High", "Low", "Close")]
                if not lo <= min(op, close) <= max(op, close) <= hi:
                    raise ValueError
                values = [close, op, hi, lo]
            if not all(math.isfinite(v) and 0 < v < 1e10 for v in values):
                raise ValueError
            if kind not in ("usd", "inr","DEXINUS","DCOILWTICO"):
                volume = r["Volume"]
                if volume in (None, "", "null", "NaN"):
                    volume = None
                else:
                    volume = float(volume)
                    if not (0 <= volume <= 2**53-1 and volume.is_integer()):
                        raise ValueError
                    volume = int(volume)
                values.append(volume)
        except (ValueError, OverflowError, TypeError):
            rejected += 1
            continue
        if label in accepted and accepted[label] != values:
            raise ValueError("Conflicting price dates")
        accepted[label] = values
    if not accepted:
        raise ValueError("No usable prices")
    return [[label, *accepted[label]] for label in sorted(accepted)], rejected


def calendar():
    for url, name, ends, length in (
        (RBI, "RBI monetary policy meeting", ("2026-04-08","2026-06-05","2026-08-05","2026-10-07",
                                            "2026-12-04","2027-02-05"), 3),
        (FED, "US FOMC meeting", ("2026-01-28","2026-03-18","2026-04-29","2026-06-17",
                                 "2026-07-29","2026-09-16","2026-10-28","2026-12-09"), 2)):
        for end in ends:
            for i in range(length):
                day = date.fromisoformat(end)-timedelta(days=i)
                yield (day.isoformat(), "", "Schedule", f"{name} · day {length-i} of {length}", None, url)


def nse_link(link):
    try:
        address = urlsplit(link)
        if (address.port not in (None, 443) or address.netloc.endswith(":")
                or any(c.isspace() for c in link) or "\\" in link):
            return False
    except ValueError:
        return False
    return (address.scheme == "https" and address.hostname in {
        "nsearchives.nseindia.com", "nsearchives.nseindia.in", "www.nseindia.com", "www.nseindia.in"
    } and not address.username and not address.password and not link.endswith("/null"))


def broadcast(value):
    # NSE filing metadata uses English month names independent of Windows locale.
    day, clock = value.split()
    d, month, year = day.split("-")
    m = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split().index(month.upper())+1
    return datetime.fromisoformat(f"{year}-{m:02}-{int(d):02}T{clock}").replace(tzinfo=IST)


def announcements(raw):
    xml = raw.decode("utf-8-sig")
    if re.search(r"<!DOCTYPE|<!ENTITY", xml, re.I):
        raise ValueError("Unsupported RSS declaration")
    for item in ElementTree.fromstring(xml).iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (TypeError, ValueError, OverflowError):
            continue
        if not title or not nse_link(link) or not published.tzinfo:
            continue
        dt = published.astimezone(IST)
        if dt <= datetime.now(IST):
            yield (dt.date().isoformat(), "", "Announcement", title[:500], dt.isoformat(), link)


def event_rows(raw, key, url):
    if key == "schedule":
        yield from calendar()
    elif key == "nse-rss":
        yield from announcements(raw)
    elif key == "announcements":
        archive = json.loads(raw)
        if archive["schemaVersion"] != 1 or archive["source"]["feedUrl"] != NSE_RSS:
            raise ValueError("Unrecognized NSE announcement archive")
        for item in archive["items"]:
            if not item.get("url") or not nse_link(item["url"]) or not item.get("publishedAt"):
                continue
            dt = datetime.fromisoformat(item["publishedAt"])
            if dt.tzinfo and dt <= datetime.now(IST):
                local = dt.astimezone(IST)
                title = " · ".join(str(item[k]) for k in ("subject","description") if item.get(k))
                if title:
                    yield (local.date().isoformat(), item["symbol"], "Announcement",
                           title[:500], local.isoformat(), item["url"])
    elif key.startswith("filings/"):
        payload = json.loads(raw)
        if payload["ticker"] != key.split("/")[1]:
            raise ValueError("Ticker mismatch")
        for r in payload["filings"]:
            if not r.get("broadcast_date") or not nse_link(r["xbrl"]):
                continue
            dt = broadcast(r["broadcast_date"])
            if dt <= datetime.now(IST):
                yield (dt.date().isoformat(), payload["ticker"], "Disclosure",
                       f"Shareholding filing · period {r['date']}", dt.isoformat(), r["xbrl"])
    elif key == "actions":
        for row in csv_rows(raw):
            if row["Series"] == "EQ" and row["Ex_Date"]:
                yield (date.fromisoformat(row["Ex_Date"]).isoformat(), row["Symbol"], "Ex-date",
                       row["Purpose"][:500] or row["Action_Type"], None, url)
    elif key == "rates":
        for row in csv_rows(raw):
            yield (date.fromisoformat(row["Date"]).isoformat(), "", "Effective date",
                   f"RBI policy · repo {row['Repo']}% · {row['Event']}", None, url)


def benchmarks():
    for key,code,unit in (("USDINR","DEXINUS","INR / USD"),("WTI","DCOILWTICO","USD / barrel")):
        yield key,None,"https://fred.stlouisfed.org/graph/fredgraph.csv?id="+code,"Macro",unit,code
    for symbol in ("NIFTY_BANK", "NIFTY_IT", "NIFTY_PHARMA", "NIFTY_500", "INDIA_VIX",
                   "NIFTY_50", "SENSEX", "NIFTY_100", "NIFTY_200", "NIFTY_MIDCAP_50"):
        yield symbol, INDIA, f"data/INDICES/{symbol}.parquet", "Indian indices", "points", "index"
    for symbol in ("DJIA", "HSI", "Nikkei 225"):
        yield symbol, GLOBAL, symbol+".csv", "International indices", "points", "world"
    yield "Gold 24K", INDIA, "data/COMMODITIES/GOLD_INR.parquet", "Gold", "INR / 10 g", "inr"
    yield "Gold USD", GOLD, "data/monthly.csv", "Gold", "USD / troy oz", "usd"


def notices():
    yield "schedule", "", RBI, "Calendar", "", "events"
    yield "rates", INDIA, "data/MACRO/rbi_policy_rates.csv", "Calendar", "", "events"
    yield "actions", INDIA, "data/CORPORATE_ACTIONS/corporate_actions.csv", "Calendar", "", "events"
    for symbol in FILING_SYMBOLS:
        yield "filings/"+symbol, MEMBERS, f"shareholding_history/data/filings_index/{symbol}.json", "Calendar", "", "events"
    yield "announcements", NSE_ARCHIVE, "public/data/announcements.json", "Calendar", "", "events"
    yield "nse-rss", "", NSE_RSS, "Calendar", "", "events"


def update_ref(client, repo):
    response, _ = fetch(client, f"https://api.github.com/repos/{repo}/commits?per_page=1", limit=1024*1024)
    sha = json.loads(response)[0]["sha"]
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid archive revision")
    return sha


def equity_tree(client, revision):
    """An upstream commit can touch other markets. Skip price blobs that did not change."""
    try:
        raw, _ = fetch(client, f"https://api.github.com/repos/{INDIA}/git/trees/{revision}?recursive=1")
        payload = json.loads(raw)
        if payload.get("truncated"):
            return {}
        return {row["path"]: row["sha"] for row in payload["tree"]
                if row["type"] == "blob" and row["path"].startswith("data/NSE/")}
    except (httpx.HTTPError, ValueError, KeyError):
        return {}  # Fall back to conditional requests for individual files.


def save(db, key, url, sha, etag, meta, values, count, rejected):
    blob = zlib.compress(dumps(values).encode(), 1)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    db.execute("INSERT OR REPLACE INTO sources VALUES(?,?,?,?,?,?,?,?,?,?)",
               (key, url, sha, now, etag, count, rejected, dumps(meta), blob, digest(blob)))
    db.execute("DELETE FROM failures WHERE key=?", (key,))


def synchronize(profile, group="all", latest=False, symbols=()):
    # The lock is held only by sync processes. WAL readers keep the last committed data.
    with closing(sqlite3.connect(profile/"public-sync.lock", timeout=0)) as lock, \
            closing(connect(profile, writing=True)) as db, \
            httpx.Client(timeout=25, follow_redirects=False, trust_env=False) as client:
        lock.execute("BEGIN IMMEDIATE")
        refs = dict(PINS)
        tree = {}
        if latest:
            refs[INDIA] = update_ref(client, INDIA)
            if group != "benchmarks" and (not symbols or ADDITIONAL.intersection(symbols)):
                refs[NSE_ARCHIVE] = update_ref(client, NSE_ARCHIVE)
            if group in ("equities","all") and (not symbols or "ICICILIFE" in symbols):
                refs[NSE_EOD] = update_ref(client, NSE_EOD)
            if group != "benchmarks" and not symbols:
                refs[MEMBERS] = update_ref(client, MEMBERS)
            if group in ("benchmarks","all"):
                refs[GOLD] = update_ref(client, GOLD)
            if group in ("equities", "all"):
                tree = equity_tree(client, refs[INDIA])
        counts = {"updated": 0, "unchanged": 0, "failed": 0}
        cached = {r["key"]: dict(r) for r in db.execute("SELECT key,url,hash,etag,meta,rows FROM sources")}

        archive_lock = threading.Lock()
        archive = {}

        def additional_prices(url, key):
            with archive_lock:
                if not archive:
                    raw, tag = fetch(client, url, limit=64*1024*1024)
                    payload = json.loads(raw)
                    archive.update(hash=digest(raw), etag=tag,
                                   symbols={s:payload.get(s) for s in ADDITIONAL})
            symbol = key.removeprefix("NSE/")
            record = archive["symbols"][symbol]
            if not record or record.get("symbol") != symbol:
                raise ValueError("Missing archive instrument")
            return record["bars"], archive["etag"], archive["hash"]

        def process(task):
            key, repo, path, category, unit, kind = task
            previous = cached.get(key)
            url = f"https://raw.githubusercontent.com/{repo}/{refs[repo]}/{quote(path)}" if repo else path
            if previous and key not in ("nse-rss","USDINR","WTI"):
                if not latest or previous["url"] == url:
                    return None
                if path in tree and tree[path] == json.loads(previous["meta"]).get("blob"):
                    return ("same", url, previous["etag"])
            if kind == "archive":
                raw, etag, sha = additional_prices(url, key)
            elif key == "schedule":
                raw, etag = dumps(list(calendar())).encode(), None
            else:
                raw, etag = fetch(client, url, previous["etag"] if previous else None)
                if raw is None:
                    return ("same", url, previous["etag"])
            if kind != "archive":
                sha = digest(raw)
            if previous and previous["hash"] == sha:
                return ("same", url, etag)
            meta = dict(category=category, unit=unit, frequency="Monthly" if kind == "usd" else "Daily")
            if kind == "archive":
                meta["note"] = "NSE community archive · unadjusted OHLC · volume unavailable"
            if kind in ("DEXINUS","DCOILWTICO"):
                meta["note"]="FRED observation dates only. Revised series, release time unknown. Context only."
            if kind == "life":
                meta["note"] = "NSE EQ · INE726G01019 · current symbol only"
            if kind == "stock":
                blob = hashlib.sha1(f"blob {len(raw)}\0".encode()+raw, usedforsecurity=False).hexdigest()
                if path in tree and tree[path] != blob:
                    raise ValueError("Source blob mismatch")
                meta["blob"] = blob
            reject = 0
            events = []
            if kind == "license":
                if "NON-COMMERCIAL RESEARCH AND PERSONAL USE LICENSE" not in raw.decode():
                    raise ValueError("Review changed data terms before refreshing")
                values = raw.decode()
            elif kind == "members":
                values = universe(raw)
            elif kind == "periods":
                values = periods(raw)
            elif kind == "events":
                events = list(dict.fromkeys(event_rows(raw, key, url)))
                if not events:
                    raise ValueError("No usable events")
                values = None
            else:
                values, reject = series(raw, kind)
                if kind == "inr":
                    meta["frequency"] = "Source dates"
                meta.update(first=values[0][0], last=values[-1][0])
                if previous:
                    old = json.loads(previous["meta"])
                    if meta["first"] > old["first"] or meta["last"] < old["last"] or len(values) < previous["rows"]:
                        raise ValueError("Refusing to replace history with a shorter series")
            return ("data", url, sha, etag, meta, values, events, reject)

        def run(tasks, required=False):
            # Keep pending downloads bounded even for the entire equity snapshot.
            with ThreadPoolExecutor(max_workers=4) as pool:
                for i in range(0, len(tasks), 8):
                    futures = [(task[0],pool.submit(process,task)) for task in tasks[i:i+8]]
                    for key, future in futures:
                        try:
                            result = future.result()
                        except (httpx.HTTPError, ValueError, TypeError, KeyError, OSError, csv.Error,
                                ElementTree.ParseError, OverflowError) as exc:
                            if required:
                                raise
                            error = f"HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__
                            print("Catalog unavailable", key, error, flush=True)
                            counts["failed"] += 1
                            with db:
                                db.execute("INSERT OR REPLACE INTO failures VALUES(?,?)", (key,error))
                            continue
                        with db:
                            if result is None or result[0] == "same":
                                if result:
                                    db.execute("UPDATE sources SET url=?,etag=? WHERE key=?", (result[1],result[2],key))
                                    db.execute("DELETE FROM failures WHERE key=?", (key,))
                                counts["unchanged"] += 1
                                continue
                            _, url, sha, etag, meta, values, events, rejected = result
                            if events:
                                if key == "nse-rss":
                                    known = {r[0] for r in db.execute("SELECT link FROM events WHERE source='announcements'")}
                                    events = [e for e in events if e[-1] not in known]
                                if key == "announcements":
                                    db.executemany("DELETE FROM events WHERE source='nse-rss' AND link=?",
                                                   [(link,) for link in {e[-1] for e in events}])
                                if key not in ("nse-rss","announcements"):
                                    db.execute("DELETE FROM events WHERE source=?", (key,))
                                db.executemany("INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?,?)",
                                               ((key,*event) for event in events))
                            count = len(events) if values is None else len(values)
                            save(db,key,url,sha,etag,meta,values,count,rejected)
                            counts["updated"] += 1
                    if len(tasks)>50 and i%80 == 0:
                        print("Catalog progress", i+len(futures), "/", len(tasks), flush=True)

        run([("terms", INDIA, "LICENSE", "Metadata", "", "license")], True)
        if group in ("all", "benchmarks"):
            run(list(benchmarks()))
        if group in ("all", "events"):
            run(list(notices()))
        if group in ("all", "equities"):
            if not symbols:
                run([("universe", MEMBERS, "index_history/data/current_snapshot/nifty_500.csv", "Metadata", "", "members"),
                     ("membership", MEMBERS, "index_history/data/index_membership_history.csv",
                      "Metadata", "", "periods")], True)
            names = read_blob(db, "universe")
            if set(symbols) - set(names):
                raise ValueError("Select symbols from the NIFTY 500 snapshot")
            tasks = []
            for symbol in sorted(set(symbols) or names):
                if symbol == "ICICILIFE":
                    repo, source, fmt = NSE_EOD, "data/chatgpt/equity/ICICILIFE.csv", "life"
                elif symbol in ADDITIONAL:
                    repo, source, fmt = NSE_ARCHIVE, "public/data/stocks.json", "archive"
                else:
                    repo, source, fmt = INDIA, f"data/NSE/{symbol}_NS.parquet", "stock"
                tasks.append(("NSE/"+symbol, repo, source, "NIFTY 500 stocks", "INR", fmt))
            run(tasks)
        summary = stats(db)
        for row in db.execute("SELECT key,rows,json_extract(meta,'$.first'),json_extract(meta,'$.last') "
                              "FROM sources WHERE key IN ('NSE/ICICILIFE','NSE/BIRET','NSE/BAGMANE','NSE/EMBASSY',"
                              "'NSE/HEGAM','Gold 24K','Gold USD','DJIA','HSI','Nikkei 225','USDINR','WTI')"):
            print("Series coverage", *row, flush=True)
        for row in db.execute("SELECT category, count(*) FROM events GROUP BY category"):
            print("Calendar coverage", *row, flush=True)
        for section, assets, rows, rejected in db.execute(
                "SELECT json_extract(meta,'$.category'), count(*),sum(rows),sum(rejected) FROM sources GROUP BY 1"):
            print("Catalog coverage", section, assets, rows, rejected, flush=True)
        print("Catalog import", dumps({**counts,**summary}), flush=True)
        return dict(**summary, **counts)


def stats(db):
    companies = read_blob(db, "universe") or {}
    coverage = sum(1 for r in db.execute("SELECT key FROM sources WHERE key LIKE 'NSE/%'") if r[0][4:] in companies)
    fallback = None
    if db.execute("SELECT 1 FROM failures WHERE key='nse-rss'").fetchone():
        row = db.execute("""SELECT s.url,s.hash,max(e.published) AS latest,count(*) AS entries
            FROM sources s JOIN events e ON e.source=s.key WHERE s.key='announcements'
            GROUP BY s.key""").fetchone()
        if row:
            fallback = dict(row, archival=True)
    return dict(equities=coverage, announcement_fallback=fallback,
                observations=db.execute("SELECT coalesce(sum(rows),0) FROM sources WHERE json_extract(meta,'$.first') IS NOT NULL").fetchone()[0],
                events=db.execute("SELECT count(*) FROM events").fetchone()[0],
                unavailable=[r[0] for r in db.execute("SELECT key FROM failures ORDER BY key")])


def mount(app, profile):
    from fastapi import HTTPException, Query

    @app.get("/research/api/markets/catalog")
    def catalog():
        with closing(connect(profile)) as db:
            db.execute("BEGIN")
            companies = read_blob(db,"universe") or {}
            assets = []
            for row in db.execute("SELECT key,url,hash,loaded,rows,rejected,meta FROM sources ORDER BY key"):
                key = row["key"]
                if key.startswith("NSE/") and key[4:] not in companies:
                    continue
                assets.append({**dict(row),**json.loads(row["meta"])})
            return dict(assets=assets, names=companies, terms=read_blob(db,"terms"), **stats(db))

    @app.get("/research/api/markets/catalog/series")
    def prices(key: str, start: date | None = None, end: date | None = None):
        if start and end and start > end:
            raise HTTPException(422,"Check the date range")
        with closing(connect(profile)) as db:
            db.execute("BEGIN")
            item = db.execute("SELECT hash,meta FROM sources WHERE key=?", (key,)).fetchone()
            if not item or "first" not in json.loads(item["meta"]):
                raise HTTPException(404,"No price history")
            intervals = None
            if key.startswith("NSE/"):
                intervals = (read_blob(db,"membership") or {}).get(key[4:],[])
            rows = read_blob(db,key)
            return dict(hash=item["hash"], intervals=intervals,
                        rows=[r for r in rows if (not start or r[0] >= start.isoformat()[:len(r[0])])
                              and (not end or r[0] <= end.isoformat()[:len(r[0])])])

    @app.get("/research/api/markets/catalog/events")
    def events(start: date | None = None, end: date | None = None, category: str = "", symbol: str = "",
               offset: int = Query(0, ge=0, le=500000)):
        if start and end and start > end:
            raise HTTPException(422,"Check the date range")
        filters = ["day BETWEEN ? AND ?"]
        args = [str(start or date.min), str(end or date.max)]
        if category:
            filters.append("category=?")
            args.append(category)
        if symbol:
            filters.append("symbol=?")
            args.append(symbol.strip().upper())
        with closing(connect(profile)) as db:
            rows = db.execute("SELECT * FROM events WHERE " + " AND ".join(filters) +
                              " ORDER BY day DESC,published DESC,symbol,source,title,link LIMIT 51 OFFSET ?",
                              [*args,offset]).fetchall()
            return dict(items=[dict(r) for r in rows[:50]], more=len(rows)>50)
