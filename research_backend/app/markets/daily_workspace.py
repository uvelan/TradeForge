"""Shared, loopback-only daily research and versioned decision records."""
import asyncio
from decimal import Decimal
from importlib.metadata import PackageNotFoundError, version
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import Field

from .. import db
from . import daily_engine as engine, daily_store as store, providers, review
from .contracts import FX, Instrument, Venue, canonical, check, digest, valid_symbol
from .daily_history import History, civil, download, quality
from .daily_store import Key

router = APIRouter(prefix="/daily")
Kind = Literal["HISTORY", "RUN", "RULE", "SIGNAL", "PLAN", "REVIEW", "NOTE", "LAYOUT", "OUTCOME"]


def scope(venue, symbol):
    check(valid_symbol(venue, symbol), "Select a supported symbol")
    return Instrument(venue=venue, symbol=symbol)


@router.get("/status")
def status(venue: Venue):
    try:
        package = version("yfinance")
    except PackageNotFoundError:
        package = None
    model = providers.env("OLLAMA_MODEL")
    items = db.rows("""SELECT symbol, count(*) AS revisions, max(created) AS updated,
                     sum(length(payload)) AS bytes FROM daily_research
                     WHERE venue=? AND kind='HISTORY' GROUP BY symbol ORDER BY symbol""", (venue,))
    return dict(yfinance=package, model=bool(model and not model.endswith(":cloud")),
                provider=providers.lane(venue), configured=providers.configured(venue),
                instruments=items, pairs=FX if venue == "FX" else [])


@router.get("/catalog")
def catalog(venue: Venue, symbol: str, before: int = Query(2**53-1, gt=0, le=2**53-1)):
    return store.catalog(scope(venue, symbol), before)


@router.get("/item/{key}")
def item(key: Key, venue: Venue, symbol: str, kind: Kind):
    return store.get(scope(venue, symbol), kind, key)


@router.get("/forex/latest")
def latest_forex(symbol: str):
    """Read the newest verified close series without fetching or changing the active broker."""
    inst = scope("FX", symbol)
    row = db.one("""SELECT * FROM daily_research WHERE venue='FX' AND symbol=? AND kind='HISTORY'
                    AND json_extract(payload,'$.data.basis')='CLOSE'
                    AND json_extract(payload,'$.data.provider')='yfinance'
                    ORDER BY json_extract(payload,'$.data.bars[#-1].date') DESC,
                             json_array_length(payload,'$.data.bars') DESC,rowid DESC LIMIT 1""",
                 (inst.symbol,))
    return store.unpack(row) if row else None


@router.post("/history")
def history(req: History):
    return download(req)


class Rule(Instrument):
    name: str = Field(min_length=2, max_length=64)
    expected: int = Field(ge=0)
    rules: engine.Rules


@router.post("/rules")
def save_rules(req: Rule):
    check(req.rules.account == "QUOTE" or (req.venue=="FX" and req.symbol.startswith("USD")),
          "USD conversion requires a USD-base pair")
    return store.save(req, "RULE", req.name, {"rules":req.rules.model_dump()}, expected=req.expected)


class Evaluation(Instrument):
    source: Key | None = None
    history: History | None = None
    rules: engine.Rules | None = None
    rule_id: Key | None = None
    holdout: str | None = None
    window: int = Field(default=63, ge=5, le=1000)
    train: int | None = Field(default=None, ge=10, le=1000)


def resolve(req):
    check(bool(req.rules) != bool(req.rule_id), "Choose saved or custom rules")
    if req.rule_id:
        return engine.Rules.model_validate(store.get(req, "RULE", req.rule_id)["data"]["rules"])
    check(req.rules.account == "QUOTE" or (req.venue == "FX" and req.symbol.startswith("USD")),
          "USD conversion requires a USD-base pair")
    return req.rules


@router.post("/run")
def run(req: Evaluation):
    rules = resolve(req)
    check(bool(req.history) != bool(req.source), "Choose a history revision or a download range")
    if req.history:
        check(req.history.symbol == req.symbol and req.history.venue == req.venue, "Wrong download instrument")
        source = download(req.history)
    else:
        source = store.get(req, "HISTORY", req.source)
    checks = quality(req, source["data"])
    data = engine.run(source, rules, req.holdout, req.window, req.rule_id, req.train)
    data["quality"] = checks
    record = store.save(req, "RUN", rules.method+" · "+source["name"], data)
    return dict(record, routing=source["routing"]) if "routing" in source else record


class Signal(Instrument):
    source: Key
    cutoff: str
    rules: engine.Rules | None = None
    rule_id: Key | None = None


@router.post("/signals")
def save_signal(req: Signal):
    source = store.get(req, "HISTORY", req.source)
    bars = source["data"]["bars"]
    index = next((i for i, b in enumerate(bars) if b["date"] == req.cutoff), -1)
    data = engine.signal(source, resolve(req), index, req.rule_id)
    return store.save(req, "SIGNAL", data["summary"]+" · "+data["rules"]["method"], data)


class Decision(Instrument):
    name: str = Field(default="Paper plan", min_length=2, max_length=64)
    expected: int = Field(ge=0)
    signal: Key | None = None
    action: Literal["LONG", "SHORT", "PASS"]
    thesis: str = Field(min_length=5, max_length=3000)
    capital: float | None = Field(default=None, gt=0, le=1e12, allow_inf_nan=False)
    risk: float | None = Field(default=None, gt=0, le=100, allow_inf_nan=False)
    entry: float | None = Field(default=None, gt=0, le=1e10, allow_inf_nan=False)
    stop: float | None = Field(default=None, gt=0, le=1e10, allow_inf_nan=False)
    target: float | None = Field(default=None, gt=0, le=1e10, allow_inf_nan=False)


@router.post("/plans")
def decision(req: Decision):
    data = req.model_dump(exclude={"venue","symbol","name","expected"})
    if req.signal:
        evidence = store.get(req, "SIGNAL", req.signal)["data"]
        data.update(source=evidence["source"], cutoff=evidence["cutoff"], rule_id=evidence["rule_id"])
    fields = [req.entry, req.stop, req.target, req.capital, req.risk]
    if req.action == "PASS":
        check(all(v is None for v in fields), "Pass decisions cannot include an active position")
    else:
        check(all(v is not None for v in fields), "A plan needs capital, risk, entry, stop and target")
        entry, stop, target, capital, risk = [Decimal(str(v)) for v in fields]
        direction = 1 if req.action == "LONG" else -1
        loss, gain = (entry-stop)*direction, (target-entry)*direction
        check(loss > 0 and gain > 0, "Stop and target must bracket entry in the chosen direction")
        check(all((x*req.scale)%1 == 0 for x in (entry, stop, target)), "Excess price precision")
        units = int(min(capital/entry, capital*risk/100/loss))
        check(0 < units <= 2**53-1, "Choose a budget and risk sufficient for a supported position size")
        data.update(units=units, planned_loss=float(loss*units), reward_r=float(gain/loss), currency=req.currency)
    data["summary"] = req.action+" · "+req.thesis[:100]
    note = req.action+" · "+req.thesis
    if req.action != "PASS":
        note += f"\nEntry {entry} · stop {stop} · target {target} · {units} units · {req.currency}"
    return store.save(req, "PLAN", req.name, data, expected=req.expected, note=note)


class Review(Instrument):
    plan: Key
    use_model: bool = False


def evidence(req):
    plan = store.get(req, "PLAN", req.plan)
    data = plan["data"]
    flags = []
    result = dict(plan=req.plan, revision=plan["revision"], action=data["action"], thesis=data["thesis"],
                  venue=req.venue, symbol=req.symbol, flags=flags, summary=f"{plan['name']} · v{plan['revision']}")
    if data.get("reward_r") is not None:
        result.update(reward_r=data["reward_r"], planned_loss=data["planned_loss"], currency=req.currency)
    if data["signal"]:
        event = store.get(req, "SIGNAL", data["signal"])["data"]
        source = store.get(req, "HISTORY", event["source"])["data"]
        bars = [b for b in source["bars"] if b["date"] <= event["cutoff"]]
        check(digest(bars) == event["visible_hash"], "Signal evidence changed", 409)
        result.update(signal=data["signal"], rule_id=event["rule_id"], cutoff=event["cutoff"],
                      status=event["status"], close=bars[-1]["close"], bars=len(bars),
                      low=min(b["low"] for b in bars[-20:]), high=max(b["high"] for b in bars[-20:]))
        if source["basis"] == "ADJUSTED":
            flags.append("Retrospective adjusted prices may reflect later corporate actions.")
        if any(d <= event["cutoff"] for d in source["missing"]):
            flags.append("Possible missing sessions before cutoff.")
        if data["action"] == "SHORT" or (data["action"] == "LONG" and event["status"] in ("EXIT","FLAT")):
            flags.append("Direction conflicts with this long-only rule.")
    else:
        flags.append("No frozen price signal. Only plan structure can be checked.")
    return result


@router.post("/review")
async def review_plan(req: Review):
    result = await asyncio.to_thread(evidence, req)
    if req.use_model:
        result.update(await review.complete({"role":"user", "content":canonical(result)}))
    return await asyncio.to_thread(store.save, req, "REVIEW", req.plan, result)


class Outcome(Instrument):
    plan: Key
    pnl: float = Field(ge=-1e12, le=1e12, allow_inf_nan=False)
    lesson: str = Field(min_length=5, max_length=3000)


@router.post("/outcomes")
def outcome(req: Outcome):
    plan = store.get(req,"PLAN",req.plan)["data"]
    check(plan["action"] != "PASS", "A pass has no position to close")
    data = dict(plan=req.plan, pnl=req.pnl, lesson=req.lesson, currency=req.currency,
                multiple=req.pnl/plan["planned_loss"], summary=f"{req.pnl} {req.currency} · self-reported")
    return store.save(req, "OUTCOME", req.plan, data, expected=0, note=data["summary"]+"\n"+req.lesson)


class Note(Instrument):
    text: str = Field(min_length=5, max_length=5000)


@router.post("/notes")
def note(req: Note):
    return store.save(req, "NOTE", "Lessons", dict(text=req.text), note=req.text)


@router.get("/journal")
def journal(venue: Venue, symbol: str | None = None, before: int = Query(2**53-1,gt=0,le=2**53-1)):
    if symbol:
        scope(venue,symbol)
    # Structured links for new records. Legacy paper records use their exact anchored title formats.
    rows = db.rows("""SELECT j.*,j.rowid AS cursor,l.symbol,r.id AS reference,r.kind AS record_kind
        FROM journal_entries j LEFT JOIN cash_journal_link l ON l.journal=j.id
        LEFT JOIN daily_research r ON r.journal=j.id
        WHERE j.rowid<? AND ((l.venue=? AND (? IS NULL OR l.symbol=?)) OR
        (l.journal IS NULL AND (instr(j.title,?)=1 OR (? IS NULL AND instr(j.title,?)=1))))
        ORDER BY j.rowid DESC LIMIT 26""",
        (before,venue,symbol,symbol,venue+" · "+(symbol+" · " if symbol else ""),symbol,venue+" forward paper "))
    return {"items":rows[:25], "next_cursor":str(rows[24]["cursor"]) if len(rows)>25 else None}


class Layout(Instrument):
    expected: int = Field(ge=0)
    interval: Literal["1D","1W","1M"]
    average: int = Field(ge=1,le=500)
    levels: list[Annotated[float, Field(gt=0,le=1e12,allow_inf_nan=False)]] = Field(max_length=20)
    alert: float | None = Field(default=None,gt=0,le=1e12,allow_inf_nan=False)
    basis: Literal["CLOSE","ADJUSTED"]


@router.post("/layout")
def layout(req: Layout):
    data = req.model_dump(exclude={"venue","symbol","expected"})
    return store.save(req, "LAYOUT", req.basis, data, expected=req.expected)


@router.get("/chart")
def chart(venue: Venue, symbol: str, source: Key, cutoff: str | None = None):
    inst = scope(venue, symbol)
    history = store.get(inst,"HISTORY",source)["data"]
    layout = store.latest(inst, "LAYOUT", history["basis"])
    opts = layout["data"] if layout else dict(interval="1D", average=20, levels=[], alert=None, basis=history["basis"])
    if cutoff:
        civil(cutoff)
    bars, hits, previous = [], [], None
    for b in history["bars"]:
        if cutoff and b["date"] > cutoff:
            break
        day = civil(b["date"])
        period = {"1D":b["date"], "1W":day.isocalendar()[:2], "1M":b["date"][:7]}[opts["interval"]]
        if not bars or period != bars[-1]["period"]:
            bars.append(dict(period=period, date=b["date"], open=b["open"], high=b["high"], low=b["low"],
                             close=b["close"], volume=b["volume"]))
        else:
            row = bars[-1]
            row.update(date=b["date"], high=max(row["high"],b["high"]), low=min(row["low"],b["low"]),
                       close=b["close"], volume=row["volume"]+b["volume"])
        target = opts["alert"]
        if previous and target and (previous < target <= b["close"] or previous > target >= b["close"]):
            hits.append(b["date"])
        previous = b["close"]
    check(bars, "No bars at this cutoff")
    n = opts["average"]
    for i, row in enumerate(bars):
        row["average"] = sum(b["close"] for b in bars[i+1-n:i+1])/n if i+1 >= n else None
    return dict(layout=opts, provider=history["provider"], through=bars[-1]["date"], revision=layout["revision"] if layout else 0, bars=bars, crossings=hits)


@router.get("/overview")
def overview(venue: Venue, cutoff: str | None = None, before: str = Query("", max_length=20)):
    """Compare like-for-like daily labels. Never total P&L across currencies."""
    if cutoff:
        civil(cutoff)
    records = db.rows("""WITH ranked AS (
        SELECT id,symbol,ROW_NUMBER() OVER (
            PARTITION BY symbol ORDER BY json_extract(payload,'$.data.bars[#-1].date') DESC, rowid DESC
        ) AS priority FROM daily_research WHERE kind='HISTORY' AND venue=? AND symbol>?
        AND json_extract(payload,'$.data.basis')='CLOSE'
        AND (? IS NULL OR json_extract(payload,'$.data.start')<=?))
        SELECT symbol,id FROM ranked WHERE priority=1 ORDER BY symbol LIMIT 26""", (venue,before,cutoff,cutoff))
    items = []
    for row in records[:25]:
        source = store.get(scope(venue,row["symbol"]),"HISTORY",row["id"])
        bars = source["data"]["bars"]
        visible = [b for b in bars if cutoff is None or b["date"]<=cutoff]
        if not visible:
            continue
        last = visible[-1]
        change = last["close"]/visible[-2]["close"]-1 if len(visible)>1 else None
        state = engine.signal(source,engine.Rules(),len(visible)-1)["status"] if len(visible)>=30 else None
        items.append(dict(symbol=row["symbol"], source=row["id"], provider=source["data"]["provider"], currency=source["data"]["currency"],
                          date=last["date"], close=last["close"], change=change, status=state))
    day = cutoff or max((row["date"] for row in items),default=None)
    current = [row for row in items if row["date"]==day and row["change"] is not None]
    performance = db.rows("""SELECT json_extract(payload,'$.data.currency') AS currency, count(*) AS count,
        sum(json_extract(payload,'$.data.pnl')) AS pnl, avg(json_extract(payload,'$.data.multiple')) AS average_r
        FROM daily_research WHERE venue=? AND kind='OUTCOME' GROUP BY currency ORDER BY currency""",(venue,)) if not cutoff else []
    return dict(items=items, day=day, advances=sum(row["change"]>0 for row in current),
                declines=sum(row["change"]<0 for row in current), performance=performance,
                next=records[24]["symbol"] if len(records)>25 else None)
