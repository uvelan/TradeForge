"""Local, explicitly simulated multi-session holdings. No live or intraday account dependencies."""
from copy import deepcopy
from datetime import date, datetime, time, timedelta
import json
import re
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from . import db, holdings_engine as engine
from .holdings_contracts import Apply, EVENT, Example, MAX_EVENTS, Name
from .holdings_example import scenario
from .markets import calendar, company_history, providers
from .markets.contracts import IST, canonical, check, digest
from .markets.stream_integrity import sequence

PREFIX = "HOLDINGS_V1/"
VERSION = 1
Through = Annotated[int, Query(ge=0, le=MAX_EVENTS)]


class _PrivateRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def guarded(request):
            try:
                response = await handle(request)
            except RequestValidationError:
                raise HTTPException(422, "Check the paper input fields, dates and consent.") from None
            response.headers["Cache-Control"] = "no-store"
            return response
        return guarded


router = APIRouter(prefix="/holdings", route_class=_PrivateRoute)


def _day_end(day):
    return int(datetime.combine(date.fromisoformat(day)+timedelta(days=1), time(), IST).timestamp())*1000-1


def _sessions(conn, event, state):
    # The first session after a decision is fixed at submission. Store the
    # schedule commitment so a later override cannot move yesterday's order.
    first = date.fromisoformat(event.day)
    asset = engine.asset_for(state,event)
    pinned = event.kind=="SESSION" and asset and (
        any(p["next_day"]==event.day for p in engine.positions(state,asset)) or
        any(o["identity"]==asset["identity"] and o["due"]==event.day for o in state["orders"].values()))
    checked = []
    for offset in range(33):
        day = first+timedelta(days=offset)
        if not offset and pinned:
            # Honor the earlier synthetic schedule commitment, even if an
            # operator later edits the calendar for another simulation.
            opened, rule = True, "PINNED_SIMULATION_OPEN"
        elif event.venue=="FX":
            opened = day.weekday()<5
            rule = "PAPER_FX_WEEKDAY_V1"
        else:
            suffix = event.venue+"/"+day.isoformat()
            row = None if conn is None else conn.execute("""SELECT payload FROM desk_policy WHERE key IN (?,?)
                ORDER BY key DESC LIMIT 1""", ("day/"+suffix,"auto-day/"+suffix)).fetchone()
            schedule = calendar.resolve_schedule(event.venue,day,row)
            check(schedule is not None, "Missing dated exchange calendar",409)
            opened, rule = not schedule.closed, schedule.model_dump()
        checked.append([day.isoformat(),opened,rule])
        check(opened or offset, "A holiday cannot supply this simulated session",409)
        if offset and opened:
            return dict(next=day.isoformat(), calendar_digest=digest([event.venue,checked]))
    raise HTTPException(409, "The next eligible session is unknown")


def _company(conn, e, now):
    # Only the selected evidence goes into the immutable book. Never resolve
    # current company information while reopening a prior revision.
    rows = company_history._load(conn,e.issuer_id,min(now,_day_end(e.day)))
    record = next((r for r in rows if r["id"]==e.receipt),None)
    check(record, "Company receipt unknown at this simulated cutoff",409)
    effective = record.get("ex_date", e.day)
    closing = record.get("action")=="MERGER"
    listings = [r for r in company_history._heads(rows).values() if r["kind"]=="LISTING"
                and r["venue"]==e.venue and r["symbol"]==e.symbol and r["start"]<=effective
                and (r["end"] is None or r["end"]>effective or
                     closing and r["end"]==effective and r["end_reason"]=="MERGER")]
    check(listings and len({r["isin"] for r in listings})==1, "Missing dated listing evidence",409)
    listing = listings[-1]
    isin = listing["isin"]
    timing = dict(listing_receipt=listing["id"], listing_ms=listing["received_ms"],
                  record_ms=record["received_ms"], known_ms=max(listing["received_ms"],record["received_ms"]))
    if record["kind"]=="FILING":
        pin = dict(issuer_id=e.issuer_id, receipt=e.receipt, **timing,
                   metrics_digest=digest(record["values"]), **{k:record[k] for k in ("period","key","replaces")})
        return dict(isin=isin,filing=pin)
    check(record["kind"]=="ACTION" and record["isin"]==isin,
          "Choose a matching corporate action or filing",409)
    terms = dict(action_id=record["key"], **{k:record[k] for k in (
        "action","replaces","ex_date","record_date","payment_date","old_units","new_units",
        "cash_paise","price_paise","target_isin")})
    return dict(isin=isin, issuer_id=e.issuer_id, action=terms, **timing)


def _evidence(conn, e, now, state):
    if e.kind in ("SESSION","SIGNAL"):
        return _sessions(conn,e,state)
    if e.kind=="COMPANY":
        return _company(conn,e,now)
    return {}


class _Book:
    def __init__(self, portfolio):
        check(isinstance(portfolio,str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,48}",portfolio),
              "Invalid simulation name")
        self.portfolio = portfolio
        self.kind = PREFIX+portfolio
        self.state = engine.empty()
        self.history = []
        self.commands = {}
        # Derived only, never supplied by clients or folded into existing event hashes.
        self.inr_closes = {}
        self.inr_flow = 0
        self.deposits = self.withdrawals = 0
        self.head = None
        self.clock = 0

    def append(self, e, evidence, clock):
        engine.require(self.clock<=clock and e.key not in self.commands, "Duplicate or reversed paper command")
        engine.require(len(self.history)<MAX_EVENTS,"Paper book event limit reached")
        outcome = engine.apply_event(self.state,e,evidence)
        accounts, positions = engine.summary(self.state)
        if e.kind=="CONVERT":
            # A fee in INR is an expense, not an external withdrawal.
            if e.source=="USD":
                self.deposits += outcome["credit"]
            else:
                self.withdrawals += e.amount
            self.inr_flow = self.deposits-self.withdrawals
        cash = next(row for row in accounts if row["currency"]=="INR")
        local = [row for row in positions if row["currency"]=="INR"]
        marked = all(row["mark_day"]==e.day and row["mark"] is not None and
                     row["status"]=="ACTIVE" for row in local)
        nav = (cash["balance"]+cash["unsettled"]+sum(row["mark"]*row["quantity"] for row in local)
               if marked else None)
        self.inr_closes[e.day] = dict(nav=nav,flow=self.inr_flow,fees=cash["fees"],
                                      deposits=self.deposits,withdrawals=self.withdrawals)
        revision = len(self.history)+1
        fields = e.model_dump()
        body = dict(version=VERSION, revision=revision, previous=self.head, stamp=clock, event=fields,
                    evidence=evidence, outcome=outcome, state_digest=digest(self.state))
        self.head = digest([self.kind,body])
        self.commands[e.key] = fields
        self.history.append(dict(outcome,revision=revision,receipt=self.head))
        self.clock = clock
        return body

    def view(self, *, preview=False):
        cash, positions = engine.summary(self.state)
        return dict(portfolio=self.portfolio, mode="PAPER", order_authority=False, preview=preview,
                    revision=len(self.history), total=len(self.history), head=self.head, reconciled=True,
                    as_of=self.state["as_of"], cash=cash, positions=positions,
                    orders=list(self.state["orders"].values()), unsettled=self.state["unsettled"],
                    exceptions=self.state["exceptions"], history=self.history,
                    actions=list(self.state["actions"].values()), filings=list(self.state["filings"].values()))


def _load(conn, portfolio, through=None):
    book = _Book(portfolio)
    rows = conn.execute(f"""SELECT id,created,payload FROM desk_report
        WHERE kind=? ORDER BY {sequence(conn)} LIMIT ?""",(book.kind,MAX_EVENTS+1)).fetchall()
    check(through is None or type(through) is int and 0<=through<=len(rows),"Revision unavailable",409)
    target = book.view() if through==0 else None
    if target is not None:
        target = deepcopy(target)
    try:
        for pin, stamp, raw in rows:
            body = json.loads(raw)
            engine.require(pin==digest([book.kind,body]))
            event = EVENT.validate_python(body["event"])
            expected = book.append(event,body["evidence"],stamp)
            engine.require(pin==book.head and body==expected)
            if through==len(book.history):
                target = deepcopy(book.view())
        pointer = conn.execute("SELECT payload FROM desk_policy WHERE key=?", (book.kind,)).fetchone()
        engine.require((pointer[0] if pointer else None)==book.head)
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, RecursionError, AttributeError, HTTPException):
        raise HTTPException(409,"Paper holdings failed integrity checks. No changes applied.") from None
    return book, dict(target,total=len(rows)) if target is not None else book.view()


def _save(conn, book, body):
    conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)",
                 (book.head,book.kind,book.clock,canonical(body)))
    conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)", (book.kind,book.head))


@router.get("")
def current(portfolio: Name="practice", through: Through | None=None):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return _load(conn,portfolio,through)[1]


def _practice(book, records, through, conn=None):
    # Use the same synthetic dates and built-in holiday table in preview and
    # persistence. Never attach the practice scenario to a user-owned account.
    for event, frozen in records[len(book.history):through]:
        at = _day_end(event.day)
        body = book.append(event,frozen or _evidence(None,event,at,book.state),at)
        if conn is not None:
            _save(conn,book,body)


@router.get("/example")
def example(through: Through | None=None):
    book, records = _Book("practice"), scenario()
    check(through is None or type(through) is int and 0<=through<=len(records),"Revision unavailable",409)
    _practice(book,records,through)
    return dict(book.view(preview=True),total=len(records))


@router.post("/example")
def save_example(req: Example):
    req = Example.model_validate(req.model_dump())
    records = scenario()
    check(req.through<=len(records),"Revision unavailable",409)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        book, view = _load(conn,req.portfolio)
        if book.history:
            engine.require(example(len(book.history))["head"]==book.head, "Practice example changed")
        if req.through<=len(book.history):
            engine.require(req.expected_head in {None, *(h["receipt"] for h in book.history)},
                           "Unknown practice receipt")
            return view
        engine.require(req.expected_head==book.head,"Practice history changed. Reload before continuing")
        _practice(book,records,req.through,conn)
        return book.view()


@router.post("")
def apply(req: Apply):
    """Serialize one simulated instruction. Exact retries never move the book backward."""
    req = Apply.model_validate(req.model_dump())
    e = req.event
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        book, view = _load(conn,req.portfolio)
        if e.key in book.commands:
            engine.require(book.commands[e.key]==e.model_dump(), "Conflicting paper command")
            return view
        engine.require(req.expected_head==book.head, "Paper history changed. Reload before continuing")
        now = providers.now()
        check(e.day<=datetime.fromtimestamp(now/1000,IST).date().isoformat(),
              "Provide an elapsed or current simulation date")
        if e.kind=="COMPANY":
            if any(c.get("receipt")==e.receipt and c.get("issuer_id")==e.issuer_id
                   and c.get("venue")==e.venue and c.get("symbol")==e.symbol for c in book.commands.values()):
                return view
        body = book.append(e,_evidence(conn,e,now,book.state),now)
        _save(conn,book,body)
        return book.view()
