"""One bounded recording per profile. A stopped or expired owner cannot append."""

import asyncio
import re
import json
from contextlib import aclosing
from uuid import uuid4
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from ..worker_lifecycle import acquire_or_release, finish_recordings, owned_thread, finish_cleanup
from .. import db
from . import price_alerts, providers, store, sources
from .contracts import Selection, canonical, check


class Capture(Selection):
    source: Literal["DEFAULT","UPSTOX","TWELVE_DATA"] = "DEFAULT"
    isins: dict[str,str] = Field(default_factory=dict,max_length=12)

    @property
    def lane(self):
        return providers.lane(self.venue) if self.source=="DEFAULT" else self.source

    def binding(self):
        if self.source=="UPSTOX":
            check(self.venue!="FX" and set(self.isins)==set(self.symbols),"Map each stock to its ISIN")
            for symbol,isin in self.isins.items():
                check(re.fullmatch("IN[A-Z0-9]{9}[0-9]",isin),"Check the stock ISIN")
            return sources.token()
        if self.source=="TWELVE_DATA":
            check(self.venue=="FX" and providers.env("TWELVE_DATA_KEY"),"Configure the FX key",503)
            return providers.env("TWELVE_DATA_KEY")
        check(providers.configured(self.venue),"Configure provider credentials first",503)
        return providers.identity(self.venue)

    minutes: int = Field(ge=1, le=480)


def claim(spec):
    key = uuid4().hex
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        stamp = providers.now()
        store.expire(conn, stamp)
        from .stream_plan import available
        available(conn, "KITE" if spec.lane.startswith("KITE_") else spec.lane, spec.venue)
        check(not conn.execute("SELECT 1 FROM market_capture WHERE state='RUNNING'").fetchone(),
              "A connected market recording is already running", 409)
        conn.execute("""INSERT INTO market_capture
                        (id,venue,provider,symbols,started,deadline,heartbeat,state)
                        VALUES(?,?,?,?,?,?,?,'RUNNING')""",
                     (key, spec.venue, spec.lane, canonical(spec.symbols),
                      stamp, stamp + spec.minutes * 60000, stamp))
    return key


def append(key, rows, issue=None):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        stamp = providers.now()
        store.expire(conn, stamp)
        session = conn.execute("SELECT * FROM market_capture WHERE id=? AND state='RUNNING'", (key,)).fetchone()
        if not session:
            return False
        if stamp >= session["deadline"]:
            conn.execute("""UPDATE market_capture SET state='COMPLETE',ended=?,heartbeat=? WHERE id=?""",
                         (stamp, stamp, key))
            return False
        if rows:
            mode = rows[0].get("mode", session["provider"])
            old = conn.execute("SELECT mode FROM desk_transport WHERE session=? ORDER BY first_seq DESC LIMIT 1",
                               (key,)).fetchone()
            if old is None or mode != old[0]:
                conn.execute("INSERT INTO desk_transport VALUES(?,?,?,?)",
                             (key, session["observations"] + 1, mode, stamp))
        latest = {}
        window = price_alerts.window(conn,session,stamp) if rows else None
        seq = session["observations"]
        gaps = session["gaps"]
        for row in rows:
            symbol = row["symbol"]
            if symbol not in latest:
                saved = conn.execute("""SELECT observed FROM market_quote WHERE session=? AND symbol=?
                    AND quality='OBSERVED' ORDER BY seq DESC LIMIT 1""", (key, symbol)).fetchone()
                latest[symbol] = saved[0] if saved else 0
            quality = row["quality"]
            if quality == "OBSERVED":
                if row["observed"] < latest[symbol]:
                    quality = "LATE"
                else:
                    latest[symbol] = row["observed"]
            gaps += int(quality != "OBSERVED")
            seq += 1
            conn.execute("INSERT INTO market_quote VALUES(?,?,?,?,?,?,?,?,?,?)",
                         (key, seq, symbol, row["observed"], row["received"], row["bid"],
                          row["ask"], row["last"], row["volume"], quality))
            px = row["bid"] if session["venue"]=="FX" else row["last"]
            if (window and quality=="OBSERVED" and px and window[0] <= row["observed"] <= row["received"] <= stamp
                    and stamp-row["observed"] <= 10000):
                conn.execute("""UPDATE desk_alert SET status='FIRED',observed=?,price=?,seq=?
                    WHERE session=? AND symbol=? AND status='ARMED' AND after_seq<? AND created<?
                    AND ((edge='ABOVE' AND level<=?) OR (edge='BELOW' AND level>=?))""",
                    (row["observed"],px,seq,key,symbol,seq,row["observed"],px,px))
            if "buy_qty" in row:
                conn.execute("INSERT INTO desk_book VALUES(?,?,?,?)",
                             (key, seq, row["buy_qty"], row["sell_qty"]))
        conn.execute("""UPDATE market_capture SET observations=?,gaps=?,heartbeat=?,reason=? WHERE id=?""",
                     (seq, gaps, stamp, issue, key))
        return True


def list_sessions(venue=None):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        store.expire(conn, providers.now())
        return [dict(r, symbols=json.loads(r["symbols"])) for r in conn.execute(
            "SELECT * FROM market_capture WHERE (? IS NULL OR venue=?) ORDER BY rowid DESC LIMIT 50",
            (venue, venue))]


def detail(key):
    with db.transaction() as conn:
        stamp = providers.now()
        stale = conn.execute("SELECT 1 FROM market_capture WHERE id=? AND state='RUNNING' AND heartbeat<?",
                             (key, stamp - 45000)).fetchone()
        if stale:
            conn.execute("BEGIN IMMEDIATE")
            store.expire(conn, stamp)
        else:
            conn.execute("BEGIN")
        session = conn.execute("SELECT * FROM market_capture WHERE id=?", (key,)).fetchone()
        check(session, "Unknown capture", 404)
        symbols = json.loads(session["symbols"])
        quotes = []
        for symbol in symbols:
            row = conn.execute("""SELECT q.*,b.buy_qty,b.sell_qty FROM market_quote q LEFT JOIN desk_book b
                               USING(session,seq) WHERE session=? AND symbol=? ORDER BY seq DESC LIMIT 1""",
                               (key, symbol)).fetchone()
            if row:
                quotes.append(dict(row,age_ms=stamp-row["received"],
                    fresh=row["quality"]=="OBSERVED" and session["state"]=="RUNNING"
                    and 0<=stamp-row["observed"]<=10000 and stamp<session["deadline"]))
        mode = conn.execute("SELECT mode FROM desk_transport WHERE session=? ORDER BY first_seq DESC LIMIT 1",
                            (key,)).fetchone()
        return dict(session, symbols=symbols, quotes=quotes, server_ms=providers.now(),
                    mode=mode[0] if mode else session["provider"])


def export(key):
    info = detail(key)
    check(info["state"] != "RUNNING", "Stop recording before export", 409)
    def stream():
        info["transports"] = db.rows("SELECT * FROM desk_transport WHERE session=? ORDER BY first_seq", (key,))
        yield canonical({k: v for k, v in info.items() if k not in ("quotes", "server_ms")}) + "\n"
        cursor = 0
        while cursor < info["observations"]:
            rows = db.rows("""SELECT q.*,b.buy_qty,b.sell_qty FROM market_quote q LEFT JOIN desk_book b
                           USING(session,seq) WHERE q.session=? AND q.seq>? ORDER BY q.seq LIMIT 1000""",
                           (key, cursor))
            if not rows:
                raise ValueError("Incomplete capture")
            for row in rows:
                cursor += 1
                if row["seq"] != cursor:
                    raise ValueError("Missing quote sequence")
                yield canonical(row) + "\n"
    return stream()


class Recorder:
    def __init__(self):
        self.tasks = {}
        self.closing = False

    async def start(self, spec):
        check(not self.closing, "Server stopping", 503)
        spec.binding()
        key = await acquire_or_release(
            asyncio.to_thread(claim, spec),
            lambda key: owned_thread(store.finish, key, "INTERRUPTED", "Start cancelled", providers.now()),
        )
        if self.closing:
            await owned_thread(store.finish, key, "INTERRUPTED", "Server stopping", providers.now())
            raise HTTPException(503, "Server stopping")
        task = asyncio.create_task(self.run(key, spec))
        self.tasks[key] = task
        task.add_done_callback(lambda _: self.tasks.pop(key, None))
        return {"id": key}

    async def stop(self, key):
        await owned_thread(store.finish, key, "STOPPED", "Operator stopped", providers.now())
        task = self.tasks.get(key)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return await owned_thread(detail, key)

    async def shutdown(self):
        self.closing = True
        await finish_cleanup(self._drain())

    async def _drain(self):
        tasks = dict(self.tasks)
        for task in tasks.values():
            task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)
        await finish_recordings(tasks, lambda key: owned_thread(
            store.finish, key, "INTERRUPTED", "Server stopped", providers.now()
        ))

    async def run(self, key, spec):
        failures = 0
        binding = spec.binding()
        try:
            while True:
                try:
                    async with aclosing(providers.updates(spec) if spec.source=="DEFAULT" else sources.stream(spec)) as source:
                        async for rows in source:
                            check(binding == spec.binding(), "Provider profile changed", 409)
                            if not await owned_thread(append, key, rows):
                                return
                            if rows:
                                failures = 0
                except HTTPException as exc:
                    failures += 1
                    if exc.status_code not in (429, 502, 503, 504) or failures >= 5:
                        await owned_thread(store.finish, key, "FAILED", exc.detail, providers.now())
                        return
                    stamp = providers.now()
                    gap = [dict(symbol=s, observed=stamp, received=stamp, quality="INTERRUPTED",
                                bid=None, ask=None, last=None, volume=None) for s in spec.symbols]
                    if not await owned_thread(append, key, gap, "Provider interrupted. Reconnecting"):
                        return
                    await asyncio.sleep(2 ** failures)
        except asyncio.CancelledError:
            raise
        except Exception:
            await owned_thread(store.finish, key, "FAILED", "Capture or storage error", providers.now())
