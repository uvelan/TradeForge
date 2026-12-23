"""Append-only synthetic cash books. Each command is replayed inside the research store."""

import json
import re
import sqlite3
from collections.abc import Sequence

from pydantic import Field

from . import db
from .markets import providers
from .markets import research_execution as sim
from .markets.contracts import Input, canonical, check, digest
from .markets.research_costs import ResearchTariff

_NAMESPACE = "RESEARCH_BOOK_V2/"
_MAX_COMMANDS = 256


class Limits(Input):
    capital_paise: int = Field(gt=0)
    risk_paise: int = Field(gt=0)
    loss_limit_paise: int = Field(gt=0)
    slots: int = Field(default=1, gt=0, le=50)
    sector_slots: int = Field(default=1, gt=0, le=50)
    max_attempts: int = Field(default=3, gt=0)
    max_age_ms: int = Field(default=60_000, ge=0)


class Request(Input):
    plan: sim.Plan
    issuer: str = Field(min_length=1, max_length=64)
    sector: str = Field(min_length=1, max_length=64)
    cash_paise: int = Field(gt=0)
    risk_paise: int = Field(gt=0)


def _initial(book_id, limits):
    capital = limits["capital_paise"]
    return dict(book_id=book_id, limits=limits, cash_paise=capital, peak_paise=capital,
                equity_paise=capital, drawdown_paise=0, max_drawdown_paise=0, fees_paise=0,
                held_paise=0, risk_paise=0, available_paise=capital, open_risk_paise=0,
                attempts=0, loss_locked=False, locks=[], clock_ms=0, orders={},
                order_authority=False, synthetic=True)


def _active(state):
    return [row for row in state["orders"].values() if row["status"] in
            ("RESERVED", "OPEN", "UNRESOLVED")]


def _refresh(state, at):
    limits = state["limits"]
    active = _active(state)
    held = sum(r["cash_paise"] for r in active)
    risk = sum(r["risk_paise"] for r in active)
    equity, exposure = state["cash_paise"], 0
    stale = False
    locks = set()
    for row in active:
        if row["status"] == "UNRESOLVED":
            locks.add("UNRESOLVED_CLOSE")
        qty = row["open_qty"]
        if not qty:
            continue
        mark = row["mark"]
        if not mark or at - mark["at_ms"] > limits["max_age_ms"]:
            stale = True
            locks.add("STALE_MARK")
            continue
        sign = 1 if row["plan"]["side"] == "BUY" else -1
        equity += sign * mark["price_paise"] * qty
        exposure += max(0, sign * (mark["price_paise"] - row["stop_paise"])) * qty
    if not stale:
        state["peak_paise"] = max(state["peak_paise"], equity)
        drawdown = state["peak_paise"] - equity
        state["max_drawdown_paise"] = max(state["max_drawdown_paise"], drawdown)
        if limits["capital_paise"] - equity >= limits["loss_limit_paise"]:
            state["loss_locked"] = True
        if exposure > limits["risk_paise"]:
            locks.add("OPEN_RISK_LIMIT")
    if state["loss_locked"]:
        locks.add("LOSS_LIMIT")
    # Neither short proceeds nor unclosed profits fund another reservation.
    settled = sum(r["net_paise"] for r in state["orders"].values() if r["status"] == "SETTLED")
    state.update(clock_ms=at, held_paise=held, risk_paise=risk, locks=sorted(locks),
                 equity_paise=None if stale else equity, drawdown_paise=None if stale else drawdown,
                 open_risk_paise=None if stale else exposure,
                 available_paise=limits["capital_paise"] + settled - held)


def _admit(state, request):
    plan = request.plan
    check(plan.decision_id not in state["orders"], "Duplicate decision", 409)
    check(plan.decision_ms >= state["clock_ms"], "Decision predates book", 409)
    _refresh(state, plan.decision_ms)
    limits = state["limits"]
    active = _active(state)
    stop = plan.stop_paise or (plan.lower_paise if plan.side == "BUY" else plan.upper_paise)
    reason = sim._rejection(plan, False)
    if state["locks"]:
        reason = state["locks"][0]
    elif state["attempts"] >= limits["max_attempts"]:
        reason = "ATTEMPT_LIMIT"
    elif len(active) >= limits["slots"]:
        reason = "SLOT_LIMIT"
    elif any(row["issuer"].casefold() == request.issuer.casefold() for row in active):
        reason = "ISSUER_LIMIT"
    elif sum(row["sector"].casefold() == request.sector.casefold() for row in active) >= limits["sector_slots"]:
        reason = "SECTOR_LIMIT"
    elif request.cash_paise > state["available_paise"]:
        reason = "CASH_LIMIT"
    elif request.risk_paise + state["risk_paise"] > limits["risk_paise"]:
        reason = "RISK_LIMIT"
    elif request.risk_paise + state["risk_paise"] > limits["loss_limit_paise"] + min(
            0, state["equity_paise"] - limits["capital_paise"]):
        reason = "LOSS_BUDGET"
    state["orders"][plan.decision_id] = dict(
        **request.model_dump(), status="REJECTED" if reason else "RESERVED", reason=reason,
        stop_paise=stop, mark=None, fills=[], open_qty=0, net_paise=None, prefix=None,
    )
    if not reason:
        state["attempts"] += 1
    _refresh(state, plan.decision_ms)


def _mark(plan, quote, qty):
    if not qty or quote is None or sim._book_issue(plan, quote):
        return None
    price, depth = ((quote.bid_paise, quote.bid_qty) if plan.side == "BUY" else (quote.ask_paise, quote.ask_qty))
    if depth >= qty:
        return {"at_ms": quote.at_ms, "price_paise": price}
    return None


def _execute(state, command):
    row = state["orders"].get(command["decision_id"])
    check(row and row["status"] in ("RESERVED", "OPEN"), "No live reservation", 409)
    plan = sim.Plan.model_validate(row["plan"])
    at = command["through_ms"] if command["through_ms"] is not None else plan.close_ms
    check(state["clock_ms"] <= at <= plan.close_ms, "Execution clock outside book window", 409)
    quotes = [sim.Quote.model_validate(q) for q in command["quotes"]]
    tariffs = [ResearchTariff.model_validate(t) for t in command["tariffs"]]
    previous = row["prefix"]
    if previous:
        old = [q for q in quotes if q.at_ms <= previous["through_ms"]]
        check(previous["digest"] == digest([[q.model_dump() for q in old], command["tariffs"]]),
              "Quote or tariff history changed", 409)
    check(not quotes or quotes[-1].at_ms <= at, "Future quote supplied", 409)
    result = sim.simulate(plan, quotes, tariffs)
    events = [e for e in result["events"] if e["at_ms"] <= at]
    fills = [e for e in events if e["kind"].endswith("_FILL")]
    check(fills[:len(row["fills"])] == row["fills"], "Prior fills changed", 409)
    sign = 1 if plan.side == "BUY" else -1
    by_time = {fill["at_ms"]: fill for fill in fills}
    held = downside = 0
    for quote in quotes:
        # Even without a fill, an executable quote can change the peak, drawdown
        # or permanent loss lock. Fold each new mark exactly once across retries.
        new = quote.at_ms >= plan.decision_ms and (not previous or quote.at_ms > previous["through_ms"])
        if new:
            check(quote.at_ms >= state["clock_ms"], "Backdated quote", 409)
            row["mark"] = _mark(plan, quote, row["open_qty"])
            _refresh(state, quote.at_ms)
        fill = by_time.get(quote.at_ms)
        if fill is None:
            continue
        amount = fill["price_paise"] * fill["quantity"]
        fee = sum(fill["fees_paise"].values())
        cash = (-amount if fill["side"] == "BUY" else amount) - fee
        check(cash == fill["cash_flow_paise"], "Fill does not reconcile", 409)
        entering = fill["kind"] == "ENTRY_FILL"
        if entering:
            held += amount + fee
            distance = sign * (fill["price_paise"] - row["stop_paise"])
            check(distance > 0, "Stop crossed before entry", 409)
            downside += distance * fill["quantity"] + fee
            check(held <= row["cash_paise"] and downside <= row["risk_paise"],
                  "Fill exceeds reservation", 409)
        if not new:
            continue
        check(not entering or not state["locks"], "Book locked at fill", 409)
        state["cash_paise"] += cash
        state["fees_paise"] += fee
        row["open_qty"] += fill["quantity"] if entering else -fill["quantity"]
        row["mark"] = _mark(plan, quote, row["open_qty"])
        row["fills"].append(fill)
        _refresh(state, fill["at_ms"])
    row["mark"] = _mark(plan, quotes[-1] if quotes else None, row["open_qty"])
    row["prefix"] = {"through_ms": at, "digest": digest([command["quotes"], command["tariffs"]])}
    if len(events) == len(result["events"]):
        row.update(status=result["status"], reason=result["reason"], net_paise=result["net_paise"])
    elif row["open_qty"]:
        row["status"] = "OPEN"
    _refresh(state, at)


def _reduce(state, command):
    if command["kind"] == "OPEN":
        check(state is None, "Book already exists", 409)
        return _initial(command["book_id"], command["limits"])
    check(state is not None, "Research book not found", 404)
    if command["kind"] == "RESERVE":
        for item in command["requests"]:
            _admit(state, Request.model_validate(item))
    else:
        check(command["kind"] == "EXECUTE", "Unknown book command", 409)
        _execute(state, command)
    return state


def _book(book_id, command=None):
    check(re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", book_id), "Invalid book ID")
    kind = _NAMESPACE + book_id
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE" if command else "BEGIN")
        sequence = "rowid" if isinstance(conn, sqlite3.Connection) else "_tf_rowid"
        records = conn.execute(f"""SELECT id,created,payload FROM desk_report WHERE kind=?
            ORDER BY created,{sequence} LIMIT ?""", (kind, _MAX_COMMANDS + 1)).fetchall()
        check(len(records) <= _MAX_COMMANDS, "Book history exceeds replay limit", 409)
        state = previous = None
        seen = set()
        for key, created, payload in records:
            record = json.loads(payload)
            check(record["previous"] == previous and record["created"] == created
                  and digest([kind, record]) == key, "Invalid research book chain", 409)
            state = _reduce(state, record["command"])
            check(digest(state) == record["state_digest"], "Book replay mismatch", 409)
            previous = key
            seen.add(digest(record["command"]))
        count = len(records)
        if command and digest(command) not in seen:
            check(count < _MAX_COMMANDS, "Research book full", 409)
            state = _reduce(state, command)
            created = max(providers.now(), records[-1][1] if records else 0)
            body = dict(command=command, previous=previous, created=created, state_digest=digest(state))
            previous = digest([kind, body])
            conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (previous, kind, created, canonical(body)))
            count += 1
        check(state is not None, "Research book not found", 404)
        return dict(state, event_count=count, head=previous)


def open_book(book_id: str, limits: Limits):
    return _book(book_id, dict(kind="OPEN", book_id=book_id, limits=limits.model_dump()))


def reserve(book_id: str, requests: Sequence[Request]):
    """Admit one simultaneous batch in descending score, then decision ID order."""
    check(1 <= len(requests) <= 50, "Expected one to fifty requests")
    check(len({r.plan.decision_ms for r in requests}) == 1, "Expected simultaneous requests")
    ordered = sorted(requests, key=lambda r: (-r.plan.score, r.plan.decision_id))
    return _book(book_id, dict(kind="RESERVE", requests=[r.model_dump() for r in ordered]))


def execute(book_id: str, decision_id: str, quotes: Sequence[sim.Quote],
            tariffs: Sequence[ResearchTariff] = (), *, through_ms: int | None = None):
    """Submit a cumulative quote prefix. Omit through_ms to finish the simulation."""
    check(len(quotes) <= 1024 and len(tariffs) <= 64, "Book evidence limit exceeded")
    check(through_ms is None or type(through_ms) is int, "Use integer UTC milliseconds")
    return _book(book_id, dict(kind="EXECUTE", decision_id=decision_id, through_ms=through_ms,
                               quotes=[q.model_dump() for q in quotes],
                               tariffs=[t.model_dump() for t in tariffs]))


def snapshot(book_id: str):
    return _book(book_id)
