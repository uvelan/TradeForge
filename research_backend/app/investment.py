"""Dated, paper-only INR allocation studies. No holdings commands or price acquisition."""
from datetime import date, datetime
import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field, model_validator

from . import db, holdings, invest_metrics, invest_rebalance
from .holdings_contracts import Name, Price
from .markets import calendar, company_history as companies, providers
from .markets.company_evidence import Day, Digest, ISIN, Issuer, Label, Venue, public_reference
from .markets.contracts import Input, IST, canonical, check, digest, valid_symbol
from .markets.stream_integrity import sequence

router = APIRouter(prefix="/investment",route_class=holdings._PrivateRoute)
PREFIX = holdings.PREFIX+"investment/"
Bps = Annotated[int,Field(ge=0,le=10000)]
Text = Annotated[str,Field(min_length=1,max_length=600)]
Reference = Annotated[str,Field(min_length=1,max_length=512)]
VERSION = "INR_RESEARCH_V1"


class Policy(Input):
    issuer_bps: Bps
    sector_bps: Bps
    invested_bps: Bps
    turnover_bps: Bps
    threshold_bps: Bps
    fee_bps: Bps
    fixed_fee: int = Field(ge=0,le=10**8)


class Candidate(Input):
    issuer: Issuer
    symbol: str = Field(min_length=1,max_length=20)
    venue: Venue
    isin: ISIN
    price: Price
    target_bps: Bps
    shares: int | None = Field(default=None,ge=1,le=10**12)
    source: Reference
    thesis: Text
    counterevidence: Text
    governance: Text | None = None
    review: Day

    @model_validator(mode="after")
    def validate_row(self):
        date.fromisoformat(self.review)
        if (not valid_symbol(self.venue,self.symbol) or not public_reference(self.source)
                or any(not s.isprintable() for s in (self.thesis,self.counterevidence,self.governance or " "))):
            raise ValueError("Check the research row")
        return self


class Level(Input):
    day: Day
    value: int = Field(gt=0,le=10**13)


class Benchmark(Input):
    name: Label
    source: Reference
    currency: Literal["INR"]
    basis: Literal["TOTAL_RETURN"]
    points: list[Level] = Field(min_length=2,max_length=2048)


class Study(Input):
    portfolio: Name
    head: Digest
    day: Day
    scope: Literal["STANDALONE","CONSOLIDATED"]
    policy: Policy
    rows: list[Candidate] = Field(min_length=1,max_length=24)
    benchmark: Benchmark | None = None

    @model_validator(mode="after")
    def validate_scope(self):
        date.fromisoformat(self.day)
        if (self.portfolio.lower()=="practice" or any(r.review<=self.day for r in self.rows)
                or len({r.issuer for r in self.rows})!=len(self.rows)
                or len({r.isin for r in self.rows})!=len(self.rows)
                or len({(r.venue,r.symbol) for r in self.rows})!=len(self.rows)
                or sum(r.target_bps for r in self.rows)>10000
                or self.benchmark and not public_reference(self.benchmark.source)):
            raise ValueError("Check dates, universe and target weights")
        return self


class Save(Input):
    study: Study
    receipt: Digest
    consent: bool


def _point(book, day):
    point = book.inr_closes.get(day)
    check(point and point["nav"] is not None and 0<point["nav"]<=2**53-1,
          "Require positive INR value and fresh closing marks on every comparison date",409)
    return point


def _performance(book, benchmark):
    if benchmark is None:
        return None
    levels = benchmark.points
    days = [level.day for level in levels]
    check(days==sorted(set(days)) and days[-1]==book.state["as_of"],"Use increasing dates through the book date")
    points = []
    first = previous = _point(book,days[0])
    for day,record in book.inr_closes.items():
        if day<days[0]:
            continue
        check(day in days or all(record[k]==previous[k] for k in ("deposits","withdrawals")),
              "Include every INR transfer date in the comparison")
        previous = record
    previous = _point(book,days[0])["flow"]
    for level in levels:
        mark = _point(book,level.day)
        points.append(dict(day=level.day,nav=mark["nav"],flow=mark["flow"]-previous,benchmark=level.value))
        previous = mark["flow"]
    last = _point(book,days[-1])
    gross = {k:last[k]-first[k] for k in ("deposits","withdrawals")}
    check(max(gross.values())<=2**53-1,"Gross transfers exceed exact range")
    return dict(invest_metrics.performance(points),points=points,name=benchmark.name,**gross,
                fees=_point(book,days[-1])["fees"]-_point(book,days[0])["fees"])


def _market(conn, venue, day, cutoff):
    key = venue+"/"+day
    raw = None if conn is None else conn.execute(
        "SELECT payload FROM desk_policy WHERE key IN (?,?) ORDER BY key DESC LIMIT 1",
        ("day/"+key,"auto-day/"+key)).fetchone()
    when = date.fromisoformat(day)
    schedule = calendar.resolve_schedule(venue,when,raw)
    return (bool(schedule and not schedule.closed and calendar.schedule_segments(schedule,when)[-1][1]<=cutoff),
            digest(schedule.model_dump()) if schedule else None)


def _screen(conn, study, row, versions, cutoff, position):
    day = study.day
    heads = [companies._project(v,day) for v in companies._heads(versions).values()]
    active = [v for v in heads if v["active"]]
    matches = [v for v in active if v["kind"]=="LISTING" and v["venue"]==row.venue
               and v["symbol"]==row.symbol and v["isin"]==row.isin]
    sectors = [v["sector"] for v in active if v["kind"]=="SECTOR"]
    memberships = [v["index"] for v in active if v["kind"]=="MEMBERSHIP"
                   and v["venue"]==row.venue and v["isin"]==row.isin]
    cap = row.shares*row.price if row.shares else None
    check(cap is None or cap<=2**53-1,"Market capitalization exceeds exact display range")
    facts = invest_metrics.metrics([v for v in active if v["kind"]=="FILING"],day=day,
                                   scope=study.scope,market_cap=cap)
    closed,calendar_pin = _market(conn,row.venue,day,cutoff)
    reasons = [code for missing,code in (
        (len(matches)!=1,"LISTING_UNVERIFIED"),(len(sectors)!=1,"SECTOR_UNKNOWN"),
        (not memberships,"MEMBERSHIP_UNKNOWN"),(not closed,"NO_COMPLETED_SESSION"),
        (not row.governance,"GOVERNANCE_UNKNOWN"),(not facts["period"],"MISSING_ANNUAL"),
        (facts["revenue_growth_bps"] is None,"GROWTH_UNKNOWN"),
        (facts["free_cash_flow"] is None,"CASH_FLOW_UNKNOWN"),
        (facts["debt_to_equity_bps"] is None,"LEVERAGE_UNKNOWN"),
        (facts["net_margin_bps"] is None,"MARGIN_UNKNOWN"),
        (facts["pe_x100"] is None,"VALUATION_UNKNOWN")) if missing]
    if facts["period"] and (date.fromisoformat(day)-date.fromisoformat(facts["period"])).days>550:
        reasons.append("ANNUAL_STALE")
    if position:
        check(closed,"Wait for the completed exchange session on every held security",409)
        check(position["mark"]==row.price and position["venue"]==row.venue and
              position["symbol"]==row.symbol,"Match the book listing and raw closing price",409)
        check(len(matches)==len(sectors)==1,"Resolve the listing and sector for each held security",409)
    sector = " ".join(sectors[0].upper().split()) if sectors else "UNKNOWN"
    cited = [dict(id=v["id"],kind=v["kind"],source=v["source"],published=v["published"],
                 received_ms=v["received_ms"]) for v in active if v["kind"] in ("SECTOR","LISTING","MEMBERSHIP","ACTION")
             or v["id"] in (facts["filing_id"],facts["prior_filing_id"])]
    return dict(issuer=row.issuer,sector=sector,metrics=facts,memberships=memberships,
                mark_source="PAPER_CLOSE" if position else "MANUAL_ASSUMPTION",price_verified=False,
                quantity=position["quantity"] if position else 0,price=row.price,target_bps=row.target_bps,
                eligible=not reasons,reasons=reasons,evidence=cited,calendar_pin=calendar_pin,
                cursor=versions[-1]["id"] if versions else None)


def _actions(book, row, versions, day):
    actions = {v["id"]:v for v in companies._heads(versions).values() if v["kind"]=="ACTION"
               and v["isin"]==row.isin and v["ex_date"]<=day}
    for asset in book.state["assets"].values():
        if asset["isin"]!=row.isin:
            continue
        applied = {v["ref"] for v in book.state["actions"].values()
                   if v["identity"]==asset["identity"] and v["quantity"]}
        check(applied<=actions.keys(),"Reconcile superseded or manual corporate actions with issuer receipts",409)
        for pin,action in actions.items():
            prior = max((d for d in asset["quantities"] if d<action["ex_date"]),default=None)
            if asset["quantities"].get(prior,0):
                check(pin in applied,"Apply the current corporate action receipt before measuring returns",409)


def _report(conn, book, study, cutoff, synthetic=None):
    view = book.view()
    check(view["head"]==study.head and view["as_of"]==study.day,"Reload the latest simulation",409)
    check(not view["exceptions"] and not any(o["currency"]=="INR" for o in view["orders"]),
          "Resolve paper exceptions and pending INR instructions first",409)
    cash = next(c for c in view["cash"] if c["currency"]=="INR")
    check(not any(e.get("venue") in ("NSE","BSE") and e.get("horizon")=="SWING"
                  for e in book.commands.values()),"Use a book without INR swing activity",409)
    # A complete liquidation still changes the book on its session day.
    for venue in {e["venue"] for e in book.commands.values() if e["kind"]=="SESSION"
                  and e["day"]==study.day and e["venue"] in ("NSE","BSE")}:
        check(_market(conn,venue,study.day,cutoff)[0],"Wait for the completed exchange session",409)
    previously_held = {asset["isin"] for asset in book.state["assets"].values()
                       if asset["currency"]=="INR" and any(asset["quantities"].values())}
    check(previously_held<={r.isin for r in study.rows},"Include former holdings to verify entitlements",409)
    positions = {p["isin"]:p for p in view["positions"] if p["currency"]=="INR"}
    check(len(positions)==sum(p["currency"]=="INR" for p in view["positions"]) and
          all(p["horizon"]=="INVEST" for p in positions.values()),"Use a dedicated INR investment book",409)
    check(set(positions)<={r.isin for r in study.rows},"Include every held ISIN before comparing exposures",409)
    end = _point(book,study.day)
    screens = []
    for row in sorted(study.rows,key=lambda r:r.issuer):
        versions = (synthetic[row.issuer] if synthetic is not None else companies._load(conn,row.issuer,cutoff))
        if row.isin in previously_held:
            check(any(v["kind"]=="LISTING" and v["isin"]==row.isin for v in companies._heads(versions).values()),
                  "Check dated listing evidence for this ISIN",409)
        _actions(book,row,versions,study.day)
        screens.append(_screen(conn,study,row,versions,cutoff,positions.get(row.isin)))
    for row in screens:
        peers = [s for s in screens if s["issuer"]!=row["issuer"] and
                 s["sector"]==row["sector"]!="UNKNOWN" and s["metrics"]["pe_x100"] is not None
                 and s["eligible"]]
        row["sector_peers"] = [dict(issuer=p["issuer"],pe_x100=p["metrics"]["pe_x100"]) for p in peers]
    fields = ("issuer","sector","quantity","price","target_bps","eligible")
    allocations = [{k:row[k] for k in fields} for row in screens]
    proposal = invest_rebalance.propose(allocations,cash=cash["balance"],available=cash["available"],
                                       unsettled=cash["unsettled"],policy=study.policy.model_dump())
    check(proposal["before"]["nav"]==end["nav"] and proposal["order_authority"] is False,
          "Exposure does not reconcile to the portfolio",409)
    proposal.update(hypothetical=True,executable=False,price_verified=False)
    result = dict(version=VERSION,mode="SYNTHETIC" if synthetic is not None else "PAPER_RESEARCH",
                  order_authority=False,study=study.model_dump(),screen=screens,proposal=proposal,
                  performance=_performance(book,study.benchmark))
    return dict(result,receipt=digest(result))


def _run(conn,study,now):
    check(study.day<=datetime.fromtimestamp(now/1000,IST).date().isoformat(),"Future research day")
    cutoff = min(holdings._day_end(study.day),now)
    book,_ = holdings._load(conn,study.portfolio)
    check(book.clock<=now,"Book clock reversed",409)
    try:
        return _report(conn,book,study,cutoff)
    except (KeyError,TypeError,ValueError,ArithmeticError):
        raise HTTPException(422,"Check amounts, statement evidence and dated benchmark levels") from None


@router.post("/preview")
def preview(study: Study):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return _run(conn,study,providers.now())


def _saved(raw, key, portfolio):
    try:
        doc = json.loads(raw)
        report = doc["report"]
        content = {k:v for k,v in report.items() if k!="receipt"}
        check(digest([PREFIX+portfolio,doc])==key and digest(content)==report["receipt"] and
              report["study"]["portfolio"]==portfolio and report["mode"]=="PAPER_RESEARCH"
              and report["order_authority"] is False,"Research receipt mismatch",409)
        return dict(doc,id=key)
    except (TypeError,ValueError,KeyError,AttributeError,RecursionError):
        raise HTTPException(409,"Research receipt unavailable") from None


@router.post("/save")
def save(req: Save):
    check(req.consent is True,"Confirm the private research record")
    study = req.study
    kind = PREFIX+study.portfolio
    index = PREFIX+"receipt/"+req.receipt
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        record = conn.execute("SELECT payload FROM desk_policy WHERE key=?",(index,)).fetchone()
        if record:
            saved = _lookup(conn,study.portfolio,record[0])
            check(saved["report"]["receipt"]==req.receipt and saved["report"]["study"]==study.model_dump(),
                  "Research receipt does not match these inputs",409)
            return saved
        now = providers.now()
        report = _run(conn,study,now)
        check(report["receipt"]==req.receipt,"Research inputs changed. Preview again before saving.",409)
        doc = dict(created_ms=now,report=report)
        key = digest([kind,doc])
        conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)",(key,kind,now,canonical(doc)))
        conn.execute("INSERT INTO desk_policy VALUES(?,?)",(index,key))
        return dict(doc,id=key)


def _lookup(conn,portfolio,key):
    row = conn.execute("SELECT payload FROM desk_report WHERE id=? AND kind=?",
                       (key,PREFIX+portfolio)).fetchone()
    check(row,"Study unavailable for this portfolio",404)
    return _saved(row[0],key,portfolio)


@router.get("/journal")
def journal(portfolio: Name, key: Digest | None = None):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        if key:
            return _lookup(conn,portfolio,key)
        rows = conn.execute(f"SELECT id,payload FROM desk_report WHERE kind=? ORDER BY {sequence(conn)} DESC LIMIT 25",
                            (PREFIX+portfolio,)).fetchall()
        items = []
        for pin,raw in rows:
            saved = _saved(raw,pin,portfolio)
            report = saved["report"]
            items.append(dict(id=pin,created_ms=saved["created_ms"],day=report["study"]["day"],
                              status=report["proposal"]["status"],head=report["study"]["head"]))
        return dict(items=items,order_authority=False)


@router.get("/example")
def example(concentrated: bool = False):
    from .invest_example import build
    book,study,records = build(concentrated)
    return _report(None,book,study,holdings._day_end(study.day),records)
