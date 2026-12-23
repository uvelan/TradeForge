"""Bounded local studies and immutable snapshots. No order or provider clients."""
import json
from threading import BoundedSemaphore
from typing import Literal

from fastapi import APIRouter

from .. import db
from . import history, providers, research_lab
from .company_evidence import Digest
from .contracts import canonical, check, digest

router = APIRouter(prefix="/research-lab")
RUN = "CASH_LAB_V1/"
AUDIT = "CASH_CHECK_V1/"
LIMIT = 500
_capacity = BoundedSemaphore(1)


def save(kind, data):
    key = digest([kind, data])
    with db.transaction() as conn:
        conn.execute("INSERT OR IGNORE INTO desk_report VALUES(?,?,?,?)",
                     (key, kind, providers.now(), canonical(data)))
    return key


def read(kind, key):
    row = db.one("SELECT payload FROM desk_report WHERE id=? AND kind=?", (key,kind))
    check(row,"Unknown research report",404)
    data = json.loads(row["payload"])
    check(digest([kind,data])==key,"Stored report failed integrity checks",409)
    return data


def summary(key, data):
    return dict(id=key, **{k:data[k] for k in ("study","summary","promotion","order_authority",
                                               "limitations","feature_digest","version")})


@router.get("")
def catalog(venue: Literal["NSE","BSE"]):
    inventory = db.rows("""SELECT h.provider,h.symbol,count(*) AS sessions,min(day) AS first,max(day) AS last
        FROM market_hours h LEFT JOIN cash_revision r USING(id)
        WHERE venue=? AND basis='TRADE' AND provider IN ('KITE_NSE','KITE_BSE','UPSTOX','YAHOO','PUBLIC_NSE_COMMUNITY')
        AND coalesce(r.blocked,0)=0 AND missing=0 AND json_extract(payload,'$.through')=json_extract(payload,'$.end')
        GROUP BY h.provider,h.symbol ORDER BY h.provider,h.symbol LIMIT 1001""",(venue,))
    recent = db.rows("""SELECT id,created,json_extract(payload,'$.study.provider') AS provider,
                     json_extract(payload,'$.study.start') AS first,json_extract(payload,'$.study.end') AS last
                     FROM desk_report WHERE kind=? ORDER BY created DESC,id LIMIT 20""",(RUN+venue,))
    brief = db.one("""SELECT id FROM desk_report WHERE kind=? AND
        json_extract(payload,'$.results.specialists') IS NOT NULL AND json_extract(payload,'$.skip') IS NULL
        ORDER BY created DESC,id LIMIT 1""",("ROUTINE_"+venue,))
    return dict(inventory=inventory[:1000],truncated=len(inventory)>1000,runs=recent,order_authority=False,
                brief=read("ROUTINE_"+venue,brief["id"])["results"]["specialists"] if brief else None)


@router.post("")
def run(spec: research_lab.Study):
    check(_capacity.acquire(blocking=False),"A lab run is already active",409)
    try:
        names = ",".join("?" for _ in spec.symbols)
        keys = db.rows(f"""SELECT h.id FROM market_hours h LEFT JOIN cash_revision r USING(id)
            WHERE venue=? AND provider=? AND basis='TRADE' AND day BETWEEN ? AND ? AND symbol IN ({names})
            AND coalesce(r.blocked,0)=0 AND missing=0 AND json_extract(payload,'$.through')=json_extract(payload,'$.end')
            ORDER BY day,symbol,h.id LIMIT ?""",(spec.venue,spec.provider,spec.start,spec.end,*spec.symbols,LIMIT+1))
        check(0<len(keys)<=LIMIT,"Select between 1 and 500 complete, undisputed sessions")
        sessions = [history.read(row["id"]) for row in keys]
        check({s["symbol"] for s in sessions}==set(spec.symbols),"Missing all history for a requested symbol",409)
        result = research_lab.evaluate(spec,sessions)
        return summary(save(RUN+spec.venue,result),result)
    finally:
        _capacity.release()


@router.get("/{venue}/{key}")
def report(venue: Literal["NSE","BSE"], key: Digest, offset: int=0):
    data = read(RUN+venue,key)
    check(0<=offset<len(data["rows"]),"Invalid decision offset")
    rows = data["rows"][offset:offset+50]
    latest = db.one("SELECT id FROM desk_report WHERE kind=? ORDER BY created DESC,id LIMIT 1",(AUDIT+key,))
    return dict(**summary(key,data),rows=rows,offset=offset,sessions=len(data["sessions"]),
                desk={d:data["desk"][d] for d in sorted({r["day"] for r in rows})},
                verification=read(AUDIT+key,latest["id"]) if latest else None)
