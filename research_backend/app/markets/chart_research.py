"""Read-only price and indicator adapters. Results are never execution evidence."""
from datetime import datetime, UTC
import json
import sqlite3
from typing import Literal

from fastapi import APIRouter
from pydantic import Field, FiniteFloat

from .. import db, indicators
from . import daily_store, history
from .contracts import Input, Instrument, check, IST, Venue

router = APIRouter()


def daily_record(venue,symbol,cutoff=None):
    """Prefer the last trading day, breaking ties by the last saved revision."""
    with db.transaction() as conn:
        sql="SELECT * FROM daily_research WHERE venue=? AND symbol=? AND kind='HISTORY'"
        args=[venue,symbol]
        if cutoff:
            sql+=" AND created<=?"
            args.append(cutoff)
        if isinstance(conn,sqlite3.Connection):
            if cutoff:
                sql+=" AND json_extract(payload,'$.data.basis')='CLOSE'"
            return conn.execute(sql+" ORDER BY json_extract(payload,'$.data.bars[#-1].date') DESC,rowid DESC LIMIT 1",tuple(args)).fetchone()
        # Keep PostgreSQL reads scoped to the listing without copying other instruments.
        latest=None
        day=""
        for row in conn.execute(sql+" ORDER BY _tf_rowid DESC",tuple(args)):
            data=json.loads(row["payload"])["data"]
            if cutoff and data["basis"]!="CLOSE":
                continue
            if data["bars"][-1]["date"]>day:
                latest,day=row,data["bars"][-1]["date"]
        return latest


@router.get("/charts/series")
def series(venue: Venue, symbol: str, interval: Literal["M1", "1D"] = "1D"):
    Instrument(venue=venue, symbol=symbol)
    if interval == "M1":
        row = db.one("""SELECT id FROM market_hours h WHERE venue=? AND symbol=? AND count>0
                        AND NOT EXISTS (SELECT 1 FROM cash_revision r WHERE r.id=h.id AND r.blocked=1)
                        ORDER BY day DESC,created DESC LIMIT 1""", (venue, symbol))
        if not row:
            return None
        d = history.read(row["id"])
        scale = d["scale"]
        bars = [dict(time=t, open=o/scale, high=h/scale, low=l/scale, close=c/scale,
                     volume=v if d["basis"]=="TRADE" else None, partial=t in d.get("incomplete", []))
                for t,o,h,l,c,v in d["bars"]]
        return dict(bars=bars, source=d["provider"], basis=d["basis"], id=row["id"], missing=d["missing"],
                    segments=d.get("segments") or [[d["start"],d["through"]+60000]])
    row = daily_record(venue,symbol)
    if not row:
        return None
    d = daily_store.unpack(row)["data"]
    bars = [dict(time=int(datetime.fromisoformat(b["date"]).replace(tzinfo=UTC).timestamp()*1000),
                 open=b["open"],high=b["high"],low=b["low"],close=b["close"],volume=b.get("volume"))
            for b in d["bars"]]
    return dict(bars=bars, source=d.get("provider") or "Saved daily", basis=d["basis"], id=row["id"],
                segments=[], missing=len(d.get("missing",[])))


VOLUME = {"vwap":"VWAP", "anchored":"Anchored VWAP", "obv":"On-balance volume",
          "mfi":"Money flow index", "cmf":"Chaikin money flow", "profile":"Volume profile"}


@router.get("/indicators/capabilities")
def capabilities():
    return [dict(id=k, label=d.label, period=d.period, render=d.render, warmup=d.warmup(d.period),
                 fields=d.required_fields) for k,d in indicators.REGISTRY.items()] + [
        dict(id=k,label=v,period=14 if k=="mfi" else 20,render="overlay" if k in ("vwap","anchored") else "pane",
             warmup={"mfi":15,"cmf":20}.get(k,1),fields=["volume"]) for k,v in VOLUME.items()]


class Price(indicators.Bar):
    volume: FiniteFloat | None = Field(default=None, ge=0, le=1e18)
    partial: bool = False


class Study(Input):
    id: str
    period: int = Field(ge=2, le=200)
    anchor: int | None = Field(default=None,ge=0)


class Request(Input):
    venue: Venue
    bars: list[Price] = Field(min_length=1,max_length=5000)
    studies: list[Study] = Field(min_length=1,max_length=8)
    volume: Literal["trade","none","proxy"] = "none"


def volume_series(bars, study, venue):
    key, n = study.id, study.period
    typical = [(b.high+b.low+b.close)/3 for b in bars]
    if key=="profile":
        low, high = min(b.low for b in bars), max(b.high for b in bars)
        size = (high-low)/n or 1
        bins = [0.] * (n if high>low else 1)
        for b in bars:
            bins[min(n-1,int((b.close-low)/size))] += b.volume
        return [dict(price=low+i*size,volume=v) for i,v in enumerate(bins)]
    points = []
    total = weighted = balance = 0.
    flows, positive, negative = [], [], []
    session = None
    for i,b in enumerate(bars):
        prev = bars[max(0,i-1)]
        if key in ("vwap","anchored"):
            if key=="anchored" and b.time<(study.anchor or 0):
                continue
            day = datetime.fromtimestamp(b.time/1000,UTC if venue=="FX" else IST).date()
            if key=="vwap" and session!=day:
                total = weighted = 0.
                session = day
            total += b.volume
            weighted += typical[i]*b.volume
            value = weighted/total if total else None
        elif key=="obv":
            balance += b.volume*((b.close>prev.close)-(b.close<prev.close))
            value = balance
        elif key=="mfi":
            change = typical[i]-typical[max(0,i-1)]
            positive.append(typical[i]*b.volume if change>0 else 0.)
            negative.append(typical[i]*b.volume if change<0 else 0.)
            up,down = sum(positive[-n:]),sum(negative[-n:])
            value = 100*up/(up+down) if i>=n and up+down else None
        else:
            flows.append((2*b.close-b.low-b.high)/(b.high-b.low)*b.volume if b.high>b.low else 0.)
            v = sum(row.volume for row in bars[max(0,i-n+1):i+1])
            value = sum(flows[-n:])/v if i+1>=n and v else None
        if value is not None:
            points.append(dict(time=b.time,value=value))
    return points


@router.post("/indicators/evaluate")
def evaluate(req: Request):
    check(not any(b.partial for b in req.bars),"Studies require completed bars")
    check(all(0<=b.time<=32503680000000 and b.high<=1e15 for b in req.bars),"Invalid research range")
    check(all(a.time<b.time for a,b in zip(req.bars,req.bars[1:])),"Prices must be strictly chronological")
    results = []
    for spec in req.studies:
        key = spec.id
        check(key in indicators.REGISTRY or key in VOLUME,"Unknown study")
        if key in VOLUME:
            check(req.volume!="none" and all(b.volume is not None for b in req.bars),"Volume unavailable")
            if key=="anchored":
                check(any(b.time==spec.anchor for b in req.bars),"Choose an anchor in this interval")
            values=volume_series(req.bars,spec,req.venue)
            results.append(dict(id=key,render="overlay" if key in ("vwap","anchored") else "pane",
                series={} if key=="profile" else {VOLUME[key]:values},profile=values if key=="profile" else []))
        else:
            try:
                results.append(indicators.calculate(req.bars,key,spec.period))
            except ValueError as exc:
                check(False,str(exc))
    return dict(results=results,order_authority=False)
