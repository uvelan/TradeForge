"""Single-session execution studies in the instrument's quote currency."""

import json
from typing import Literal

from pydantic import Field

from .. import db, domain
from ..schemas import JournalInput
from . import history
from .contracts import Input, MarketSide, canonical, check, digest


class Study(Input):
    source: str = Field(pattern="^[a-f0-9]{64}$")
    mode: Literal["MANUAL", "OPENING_RANGE"]
    index: int = Field(ge=0, le=1439)
    side: MarketSide
    capital: int = Field(ge=100, le=100000000)
    risk_bps: int = Field(ge=1, le=200)
    stop_bps: int = Field(ge=1, le=3000)
    reward_bps: int = Field(ge=1000, le=100000)
    cost_bps: int = Field(ge=0, le=500)
    friction: int = Field(ge=0, le=100000)
    fixed_cost: int = Field(ge=0, le=1000000)
    max_quantity: int = Field(ge=1, le=10000000)
    note: str = Field(min_length=5, max_length=800)


def ceil(a, b):
    return (a + b - 1) // b


def signal(data, request):
    bars = data["bars"]
    if request.mode == "MANUAL":
        check(request.index < len(bars), "Select a decision candle")
        return request.index
    check(data["venue"] != "FX" and data["basis"] == "TRADE",
          "The opening range requires Indian trade volume, not quote counts")
    check(len(bars) >= 16 and bars[0][0] == data["start"], "Opening range is missing")
    high, low = max(b[2] for b in bars[:15]), min(b[3] for b in bars[:15])
    weighted = volume = 0
    for i, (ms, _, h, l, c, v) in enumerate(bars):
        check(ms == data["start"] + i * 60000, "Gap before the decision. Signal withheld.")
        if i >= 15 and volume > 0 and 2 * v * i >= 3 * volume:
            if request.side == "BUY" and c > high and 3 * c * volume > weighted:
                return i
            if request.side == "SELL" and c < low and 3 * c * volume < weighted:
                return i
        weighted += (h + l + c) * v
        volume += v
    return None


def calculate(data, req):
    check(data["basis"] != "INDEX" and data.get("provider") != "DUKASCOPY_MIRROR",
          "Reference replay only. This source does not support paper fills.", 409)
    bars, scale = data["bars"], data["scale"]
    i = signal(data, req)
    result = dict(status="NO_SIGNAL", decision=i, quantity=0, net=None,
                  currency=data["currency"], scale=scale, schema="M1_PAPER_V1")
    if i is None:
        return result
    if i + 1 == len(bars) or bars[i+1][0] != bars[i][0] + 60000:
        return dict(result, status="NO_ENTRY_QUOTE")
    sign = 1 if req.side == "BUY" else -1
    entry = bars[i+1][1] + sign * req.friction
    distance = ceil(entry * req.stop_bps, 10000)
    stop = entry - sign * distance
    target = entry + sign * ceil(distance * req.reward_bps, 10000)
    check(min(entry, stop, target) > req.friction, "Invalid modeled price")
    check((max(max(b[2] for b in bars), target) + req.friction) * req.max_quantity <= 2**51,
          "Reduce maximum quantity for exact accounting at this price scale")
    capital = req.capital * scale
    budget = capital * req.risk_bps // 10000
    stop_fill = stop - sign * req.friction

    def charge(price, qty):
        return req.fixed_cost + ceil(price * qty * req.cost_bps, 10000)

    def loss(qty):
        return qty * (distance + req.friction) + charge(entry, qty) + charge(stop_fill, qty)

    lo, hi = 0, min(req.max_quantity, capital // entry)
    while lo < hi:
        q = (lo + hi + 1) // 2
        if entry * q + charge(entry, q) <= capital and loss(q) <= budget:
            lo = q
        else:
            hi = q - 1
    if lo == 0:
        return dict(result, status="RISK_BLOCKED", budget=budget)
    result.update(entry=entry, stop=stop, target=target, quantity=lo, budget=budget,
                  planned_loss=loss(lo), entry_ms=bars[i+1][0], status="UNPRICED")
    for j in range(i + 1, len(bars)):
        ms, opening, high, low, close, _ = bars[j]
        if ms != bars[j-1][0] + 60000:
            return dict(result, reason="MISSING_MINUTE")
        adverse, favorable = (low, high) if sign == 1 else (high, low)
        if sign * (opening - stop) <= 0:
            price, reason = opening, "STOP_GAP"
        elif sign * (opening - target) >= 0:
            price, reason = target, "TARGET"
        elif sign * (adverse - stop) <= 0:
            price, reason = stop, "STOP"
        elif sign * (favorable - target) >= 0:
            price, reason = target, "TARGET"
        elif ms + 60000 == data.get("end", data["start"] + (375 if data["venue"] != "FX" else 1440) * 60000):
            price, reason = close, "SESSION_END"
        else:
            continue
        exit_price = price - sign * req.friction
        if exit_price <= 0:
            return dict(result, reason="INVALID_PRICE")
        gross = sign * (exit_price - entry) * lo
        costs = charge(entry, lo) + charge(exit_price, lo)
        return dict(result, status="CLOSED", exit_ms=ms, exit=exit_price, reason=reason,
                    gross=gross, costs=costs, net=gross - costs)
    return dict(result, reason="SESSION_INCOMPLETE")


def save(req):
    source = history.read(req.source)
    result = calculate(source, req)
    payload = {"request": req.model_dump(), "result": result}
    key = digest(payload)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        check(not conn.execute("SELECT 1 FROM cash_revision WHERE id=? AND blocked=1",(req.source,)).fetchone(),
              "Source disputed while saving study",409)
        row = conn.execute("SELECT journal,payload FROM market_study WHERE id=?", (key,)).fetchone()
        if row:
            check(row["payload"] == canonical(payload), "Study integrity mismatch", 409)
            journal = row["journal"]
        else:
            title = f"{source['venue']} · {source['symbol']} · {source['day']} · paper"
            net = "unavailable" if result["net"] is None else f"{result['net']/source['scale']:.5f}"
            note = (f"{req.mode} {req.side} · {source['basis']} · {result['status']}\n"
                    f"Modeled net {net} {source['currency']} · {result['quantity']} units\n"
                    f"Evidence {key}\n{req.note}")
            journal = domain.insert_journal(conn, JournalInput(kind="R", title=title, content=note,
                                              tags=["paper", "markets", source["venue"].lower()]))[0]
            conn.execute("INSERT INTO market_study VALUES(?,?,?,?,?)",
                         (key, req.source, canonical(payload), journal, db.utc_now()))
    try:
        domain.journal_materialize()
    except OSError as exc:
        from fastapi import HTTPException
        raise HTTPException(503, "Saved. Repeat the same study to refresh the journal file.") from exc
    return dict(payload, id=key, journal=journal)


def list_studies(source):
    rows = db.rows("SELECT * FROM market_study WHERE source=? ORDER BY rowid DESC LIMIT 50", (source,))
    output = []
    for row in rows:
        payload = json.loads(row["payload"])
        check(digest(payload) == row["id"] and payload["request"]["source"] == source,
              "Corrupt study evidence", 409)
        output.append(dict(payload, id=row["id"], journal=row["journal"]))
    return output
