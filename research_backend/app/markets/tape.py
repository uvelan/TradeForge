"""Incremental market bars. A quote-count bar cannot supply exchange volume."""

import asyncio
import json
from datetime import timedelta

from fastapi import HTTPException

from .. import db
from . import providers as p, history
from .contracts import Instrument, Selection, Session, canonical, check, digest


class Range(Selection):
    start: str
    end: str


def review_sources(payload):
    keys=[payload["source"]]
    keys.extend(peer["id"] for event in payload.get("events",[])
                for peer in event.get("window",{}).get("matched",[]))
    keys.extend(match["source"] for match in payload.get("similar",[]) if match.get("source"))
    return sorted(set(keys))


def report(kind, payload):
    key = digest([kind, payload])
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if kind in ("PORTFOLIO","WALK","REVIEW"):
            keys=review_sources(payload) if kind=="REVIEW" else payload["request"]["ids"]
            check(not conn.execute("""SELECT 1 FROM cash_revision WHERE blocked=1 AND id IN
                 (SELECT value FROM json_each(?)) LIMIT 1""",(canonical(keys),)).fetchone(),
                 "Source disputed during analysis",409)
        if kind == "PORTFOLIO":
            names = [r[0] for r in conn.execute("""SELECT DISTINCT provider FROM market_hours
                     WHERE id IN (SELECT value FROM json_each(?)) ORDER BY provider""",(canonical(keys),))]
            if len(names)>1:
                payload = dict(payload, warning="Mixed price providers · " + ", ".join(names))
                key = digest([kind, payload])
        conn.execute("INSERT OR IGNORE INTO desk_report VALUES(?,?,?,?)",
                     (key, kind, p.now(), canonical(payload)))
    return dict(payload, id=key)


def saved(key):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return read_report(conn, key)


def public_report(kind):
    check(kind not in ("ROLLING_CAPTURE_V1","PAPER_DESK_V1") and not kind.startswith(
          ("STREAM_V1/","FEATURE_V1/","EVENT_V1/","LEARNER_V1/","PAPER_POOL_V1/","PAPER_ALIAS_V1/",
           "PAPER_RUN_V1/","HOLDINGS_V1/","STUDY_V1/")),
          "Report unavailable", 404)


def read_report(conn, key):
    row = conn.execute("SELECT * FROM desk_report WHERE id=?", (key,)).fetchone()
    check(row, "Report unavailable", 404)
    public_report(row["kind"])
    result = json.loads(row["payload"])
    check(digest([row["kind"], result]) == key, "Report digest mismatch", 409)
    ids=result.get("request",{}).get("ids",[])
    if row["kind"]=="REVIEW" and result.get("source"):
        ids=review_sources(result)
    if ids and conn.execute("""SELECT 1 FROM cash_revision WHERE blocked=1 AND id IN
                         (SELECT value FROM json_each(?)) LIMIT 1""",(canonical(ids),)).fetchone():
        result=dict(result,warning="Quarantined source. Historical inspection only.",quarantined=True)
    return dict(result, id=key)


def period(spec):
    from datetime import date
    try:
        start, end = date.fromisoformat(spec.start), date.fromisoformat(spec.end)
    except ValueError:
        raise HTTPException(422, "Use calendar dates") from None
    check(0 <= (end-start).days <= 365, "Choose up to 366 calendar days")
    return [start + timedelta(days=i) for i in range(1+(end-start).days)]


async def backfill(spec):
    days = period(spec)
    check(len(days)*len(spec.symbols) <= 90, "At most 90 instrument-days per request")
    result = []
    async with p.client(spec.venue) as connection:
        tokens = await p.instruments(connection, spec.symbols, spec.venue) if spec.venue != "FX" else {}
        for day in days:
            for symbol in spec.symbols:
                item = Session(venue=spec.venue, day=day.isoformat(), symbol=symbol)
                state = dict(day=item.day, symbol=symbol)
                result.append(state)
                try:
                    start, end = await asyncio.to_thread(lambda: item.bounds)
                    cutoff = p.now()
                    through = min(int(end.timestamp()*1000), cutoff//60000*60000)
                    check(through > int(start.timestamp()*1000), "No completed minutes")
                    old = await asyncio.to_thread(db.one, """SELECT id FROM market_hours
                        WHERE venue=? AND symbol=? AND day=? AND provider=?
                        ORDER BY rowid DESC LIMIT 1""", (spec.venue, symbol, item.day, p.lane(spec.venue)))
                    previous = await asyncio.to_thread(history.read, old["id"], inspection=True) if old else None
                    if previous and previous["through"] == through == previous.get("end") and not previous["missing"]:
                        state.update(status="CONFLICT" if previous.get("quarantined") else "CACHED", id=old["id"])
                        continue
                    await asyncio.sleep(.51 if tokens else .15)
                    rows = await p.fetch_history(connection, item, tokens.get(symbol))
                    bars = await asyncio.to_thread(history.normalize, item, rows, cutoff)
                    if previous and tokens:
                        bars=history.extend_cash(previous,"M1",bars)
                    elif previous:
                        known = {b[0]: b for b in previous["bars"]}
                        check(all(known.get(b[0], b) == b for b in bars), "Source revision conflicts with saved bars", 409)
                        bars = sorted((known | {b[0]: b for b in bars}).values())
                    data = await asyncio.to_thread(history.publish, item, p.lane(spec.venue),
                        "TRADE" if tokens else "MID", "M1", bars, cutoff)
                    state.update(status="CONFLICT" if data.get("quarantined") else "PARTIAL" if data["missing"] or data["through"]!=data["end"] else "READY", id=data["id"], missing=data["missing"])
                except HTTPException as exc:
                    state.update(status="UNAVAILABLE", reason=str(exc.detail))
    return result


def aggregate(state, q, venue):
    bucket = q["observed"] // 60000 * 60000
    if q["quality"] != "OBSERVED":
        state["gap"] = True
        state["volume"] = None
        return None
    price = q["bid"] if venue == "FX" else q["last"]
    if not price:
        state["gap"] = True
        return None
    bar = state.get("bar")
    prior = state.get("volume")
    volume = q["volume"]
    if venue == "FX":
        delta = 1
    elif prior is None or volume is None or volume < prior:
        delta = 0
        if volume is None or (prior is not None and volume < prior):
            state["gap"] = True
    else:
        delta = volume - prior
    state["volume"] = volume
    if not bar or bucket > bar[0]:
        state["bar"] = [bucket, price, price, price, price, delta]
        return bar
    if bucket == bar[0]:
        bar[2] = max(bar[2], price)
        bar[3] = min(bar[3], price)
        bar[4] = price
        bar[5] += delta
    return None


def live(key, symbol):
    row = db.one("SELECT * FROM market_capture WHERE id=?", (key,))
    check(row and symbol in json.loads(row["symbols"]), "Select a matching recording", 404)
    inst = Instrument(symbol=symbol, venue=row["venue"])
    rows = db.rows("""SELECT q.*,b.buy_qty,b.sell_qty FROM market_quote q LEFT JOIN desk_book b
        USING(session,seq) WHERE session=? AND symbol=? ORDER BY seq DESC LIMIT 4096""", (key,symbol))
    state, bars = {}, []
    partial=set()
    prior=None
    flagged=False
    for q in reversed(rows):
        minute=q["observed"]//60000*60000
        if prior is None and (minute<row["started"] or len(rows)==4096):
            partial.add(minute)
        if inst.venue!="FX" and (not q["observed"]<=q["received"]<=minute+60000
                or q["received"]-q["observed"]>10000 or not 0<(q["bid"] or 0)<=(q["ask"] or 0)
                or prior and (q["observed"]<=prior["observed"] or q["received"]<prior["received"])):
            partial.add(minute)
            flagged=True
        done = aggregate(state, q, inst.venue)
        if state.pop("gap",False):
            partial.add(minute)
            flagged=True
        if done and minute-done[0]>60000:
            partial.update((done[0],minute))
            flagged=True
        prior=q
        if done:
            bars.append(done)
    if state.get("bar"):
        bars.append(state["bar"])
    depth = next((q for q in rows if q["buy_qty"] is not None), None)
    anchor = bars[0][0] if bars else row["started"]
    start = (anchor//86400000*86400000 if inst.venue=="FX"
             else (anchor+19800000)//86400000*86400000+13500000)
    segments=[]
    if inst.venue!="FX":
        from .calendar import bounds, segments as schedule_segments
        from datetime import datetime
        segments=schedule_segments(inst.venue,datetime.fromtimestamp(anchor/1000,inst.zone).date())
        start=int(bounds(inst.venue,datetime.fromtimestamp(anchor/1000,inst.zone).date())[0].timestamp()*1000)
    return dict(id=key, symbol=symbol, venue=inst.venue, scale=inst.scale, currency=inst.currency,start=start,
                bars=bars[-180:], missing=None, provider=row["provider"], basis="LIVE",
                segments=segments, current=row["state"], partial=True, flagged=flagged,
                incomplete=[b[0] for b in bars[-180:] if b[0] in partial or
                            (segments and not any(a<=b[0]<end for a,end in segments))],
                depth=depth if depth and rows[0]["seq"] == depth["seq"] else None)
