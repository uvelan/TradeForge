"""Content-addressed M1 sessions. Preserve missing intervals and quote provenance."""

import csv
import hashlib
import io
import json
from datetime import UTC, datetime

from fastapi import HTTPException
from pydantic import Field

from .. import db
from . import calendar, capture, providers, disputes
from .contracts import Session, canonical, check, digest, timestamp, units


class CSVDay(Session):
    csv_text: str = Field(min_length=20, max_length=240000)


class RecordedDay(Session):
    session: str = Field(pattern="^[a-f0-9]{32}$")


def intervals(spec,start,end):
    if spec.venue=="FX":
        return [[start,end]]
    return calendar.segments(spec.venue,datetime.fromisoformat(spec.day).date())


def normalize(spec, rows, cutoff, *, minutes=1):
    check(minutes == 1 or (spec.venue == "FX" and minutes == 60), "Unsupported bar interval")
    step = minutes * 60000
    start, end = (int(t.timestamp()) * 1000 for t in spec.bounds)
    bars = []
    ranges=intervals(spec,start,end)
    previous = start - step
    for line, row in enumerate(rows, 2):
        check(len(row) == 6, f"Expected six fields on row {line}")
        ms = timestamp(row[0])
        check(datetime.fromisoformat(row[0]).microsecond == 0, "Subsecond candle open")
        check(ms % step == 0 and any(a<=ms and ms+step<=b for a,b in ranges) and ms > previous,
              f"Out of session, duplicate or unordered M{minutes} candle on row {line}")
        previous = ms
        opening, high, low, close = (units(x, spec.scale) for x in row[1:5])
        check(low <= min(opening, close) <= max(opening, close) <= high, f"Inconsistent OHLC on row {line}")
        volume = units(row[5], 1, zero=True)
        if ms + step <= cutoff:
            bars.append([ms, opening, high, low, close, volume])
    check(bars, f"No completed M{minutes} bars in the selected session", 404)
    return bars


def extend_cash(previous,source,bars):
    # Only combine compatible pages. Publish contradictory pages as received so
    # the writer can quarantine both originals, never create a hybrid revision.
    if previous.get("quarantined") or previous["source"]!=source:
        return bars
    known={b[0]:b for b in previous["bars"]}
    if any(b[0] in known and known[b[0]]!=b for b in bars):
        return bars
    return sorted((known|{b[0]:b for b in bars}).values())


def publish(spec, provider, basis, source, bars, cutoff):
    check(bars, "No eligible bars in the selected session", 404)
    check(all(b[0]%60000==0 and (not i or b[0]>bars[i-1][0]) for i,b in enumerate(bars)),
          "Duplicate or unordered session minutes",409)
    start, end = (int(t.timestamp()) * 1000 for t in spec.bounds)
    through = min(end, cutoff // 60000 * 60000)
    check(start <= bars[0][0] <= bars[-1][0] < through, "Calendar changed during import", 409)
    ranges=intervals(spec,start,end)
    check(all(any(a<=bar[0]<b for a,b in ranges) for bar in bars),"Bar during exchange break",409)
    expected=sum(max(0,min(through,b)-a)//60000 for a,b in ranges)
    payload = dict(venue=spec.venue, symbol=spec.symbol, day=spec.day, scale=spec.scale,
                   currency=spec.currency, provider=provider, basis=basis, source=source,
                   start=start, end=end, through=through, missing=expected-len(bars), bars=bars)
    if len(ranges)>1:
        payload["segments"]=ranges
    key = digest(payload)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""INSERT INTO market_hours VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",
                     (key, spec.venue, spec.symbol, spec.day, provider, basis, len(bars),
                      payload["missing"], canonical(payload), db.utc_now()))
        disputes.index(conn,key,payload)
    return read(key, inspection=True)


def read(key, *, inspection=False):
    row = db.one("""SELECT h.payload,coalesce(r.blocked,0) AS blocked FROM market_hours h
                    LEFT JOIN cash_revision r USING(id) WHERE h.id=?""",(key,))
    check(row, "Unknown session", 404)
    payload = json.loads(row["payload"])
    check(digest(payload) == key, "Session failed digest validation", 409)
    if row["blocked"]:
        check(inspection,"Disputed cash history. Review provider evidence first.",409)
        return dict(payload,id=key,quarantined=True)
    return dict(payload, id=key)


def from_csv(spec):
    try:
        reader = csv.reader(io.StringIO(spec.csv_text.lstrip("\ufeff")), strict=True)
        check(next(reader, []) == ["time", "open", "high", "low", "close", "volume"],
              "Expected time,open,high,low,close,volume")
        cutoff = providers.now()
        bars = normalize(spec, reader, cutoff)
    except csv.Error as exc:
        raise HTTPException(422, "Malformed candle CSV") from exc
    return publish(spec, "CSV", "TRADE" if spec.venue != "FX" else "MID",
                   hashlib.sha256(spec.csv_text.encode()).hexdigest(), bars, cutoff)


def from_provider(spec, rows, cutoff):
    return publish(spec, providers.lane(spec.venue), "TRADE" if spec.venue != "FX" else "MID",
                   "M1", normalize(spec, rows, cutoff), cutoff)


def from_recording(spec):
    info = capture.detail(spec.session)
    check(info["state"] != "RUNNING" and info["venue"] == spec.venue and spec.symbol in info["symbols"],
          "Select a stopped recording for this instrument", 409)
    start, end = (int(t.timestamp()) * 1000 for t in spec.bounds)
    cutoff = min(end, info["ended"], info["heartbeat"], info["deadline"]) // 60000 * 60000
    first = max(start, (info["started"] + 59999) // 60000 * 60000)
    bars, interrupted, closing = {}, set(), {}
    with db.transaction() as conn:
        for q in conn.execute("""SELECT q.*,b.buy_qty,b.sell_qty FROM market_quote q
                LEFT JOIN desk_book b ON q.session=b.session AND q.seq=b.seq
                WHERE q.session=? AND q.symbol=? ORDER BY q.seq""",
                              (spec.session, spec.symbol)):
            bucket = q["observed"] // 60000 * 60000
            if q["quality"] != "OBSERVED" or q["received"]>bucket+60000:
                interrupted.add(q["received"] // 60000 * 60000)
                interrupted.add(bucket)
                continue
            if not first <= bucket < cutoff:
                continue
            price = q["bid"] if spec.venue == "FX" else q["last"]
            if price is None:
                interrupted.add(bucket)
                continue
            bar = bars.setdefault(bucket, [bucket, price, price, price, price, 0])
            bar[2], bar[3], bar[4] = max(bar[2], price), min(bar[3], price), price
            bar[5] += 1
            closing[bucket]={k:q[k] for k in ("seq","observed","received","bid","ask","buy_qty","sell_qty")}
    valid=sorted(bars.keys()-interrupted)
    source=dict(session=spec.session,clock="RECEIVED_BY_CLOSE",closing=[closing[k] for k in valid])
    return publish(spec, info["provider"], "SAMPLED_BID" if spec.venue == "FX" else "SAMPLED_LAST",
                   source, [bars[k] for k in valid], cutoff)


def catalog(venue, symbol, before):
    return db.rows("""SELECT rowid AS cursor,id,venue,symbol,day,provider,basis,count,missing,created
        FROM market_hours WHERE venue=? AND symbol=? AND rowid<? ORDER BY rowid DESC LIMIT 50""",
        (venue, symbol, before))


def export(key):
    entry = read(key)
    out = io.StringIO()
    writer = csv.writer(out)
    mirror = entry["provider"] == "DUKASCOPY_MIRROR"
    column = "observations" if entry["basis"].startswith("SAMPLED") else "volume"
    if entry["basis"] == "INDEX":
        column = "constituent_volume"
    if mirror:
        writer.writerow(["time", "bid_open", "bid_high", "bid_low", "bid_close", "ask_close", "quote_count"])
    else:
        writer.writerow(["time", "open", "high", "low", "close", column])
    for index, (ms, *values, volume) in enumerate(entry["bars"]):
        if mirror:
            values.append(entry["source"]["ask_close_units"][index])
        writer.writerow([datetime.fromtimestamp(ms // 1000, UTC).isoformat(),
                         *(f"{x / entry['scale']:.{len(str(entry['scale'])) - 1}f}" for x in values), volume])
    return out.getvalue()


def bridge(spec,provider):
    """Reuse the archive resolver. Never move a late receipt back to the M1 close."""
    from ..indicator_coverage import closed_candle_receipt
    from ..mt5_session_clock import SESSION_ZONES, session_utc_open, archived_availability
    from ..saved_history import chart_range
    check(spec.venue=="FX" and provider in ("MT5","DUKASCOPY"), "Choose a saved FX source")
    first,last=(int(t.timestamp()) for t in spec.bounds)
    cutoff=min(providers.now()//60000*60,last)
    try:
        data=chart_range(provider,spec.symbol,"M1",first,cutoff,60,1440,range_domain="UTC")
        rows=[]
        omitted=0
        for bar in data["candles"]:
            if provider=="MT5":
                zone=SESSION_ZONES.get(data["feed_id"])
                check(zone,"No verified UTC mapping for this feed",409)
                start=session_utc_open(bar["time"],60,zone)
                receipt=archived_availability(bar,"M1",data)
            else:
                start=bar["time"]
                receipt=closed_candle_receipt(bar,60)
            if start is None or receipt!=start+60:
                omitted+=1
                continue
            rows.append([datetime.fromtimestamp(start,UTC).isoformat(),
                         *(bar[k] for k in ("open","high","low","close")),bar["volume"]])
        bars=normalize(spec,rows,cutoff*1000)
        return publish(spec,provider+"_SAVED",data["price_basis"],dict(feed=data["feed_id"],
            partitions=data["partitions"],excluded_late_or_ambiguous=omitted),bars,cutoff*1000)
    except FileNotFoundError:
        raise HTTPException(404,"No matching saved M1 history") from None
    except (ValueError,OSError,RuntimeError,KeyError):
        raise HTTPException(409,"Saved source identity, receipt or price could not be verified") from None
