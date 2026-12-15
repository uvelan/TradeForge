"""Connected market endpoints inherit local-origin controls from the parent router."""

import hashlib
import json

from fastapi import APIRouter, HTTPException, Query, Request
import httpx
from pydantic import Field

from .. import db
from . import broker, calendar, forward, history, intelligence, portfolio, providers, review, tape
from .contracts import Input, Venue, check, timestamp

router=APIRouter()


class Login(Input):
    request_token: str = Field(pattern="^[a-zA-Z0-9_-]{6,180}$")


@router.post("/kite/session")
async def login(item: Login):
    key,secret = providers.env("KITE_API_KEY"),providers.env("KITE_API_SECRET")
    pin = providers.env("KITE_USER_ID")
    check(key and secret and pin,"Set the API key, secret and pinned Kite user ID on the server",403)
    check(not db.one("SELECT 1 FROM market_capture WHERE state='RUNNING' AND venue!='FX'"),
          "Stop the Indian recording before changing identity",409)
    checksum = hashlib.sha256((key+item.request_token+secret).encode()).hexdigest()
    try:
        async with httpx.AsyncClient(timeout=10,trust_env=False) as client:
            response = await client.post(providers.KITE+"/session/token",
                headers={"X-Kite-Version":"3"},data={"api_key":key,"request_token":item.request_token,"checksum":checksum})
            response.raise_for_status()
            data=response.json()["data"]
            check(data["user_id"]==pin and data["access_token"],"Connected user mismatch",403)
            providers._token=data["access_token"]
    except (httpx.HTTPError,ValueError,KeyError,TypeError):
        raise HTTPException(403,"Kite session exchange failed") from None
    return {"user":pin}


@router.get("/preferences")
def preferences():
    from urllib.parse import urlencode
    key = providers.env("KITE_API_KEY")
    return dict(kite_login="https://kite.zerodha.com/connect/login?"+urlencode({"v":3,"api_key":key})
                if key and providers.env("KITE_API_SECRET") else None,
                direct=broker.enabled(),locked=broker.locked(),model=providers.env("OLLAMA_MODEL") or None,
                calendar=[json.loads(r["payload"]) for r in db.rows(
                    "SELECT payload FROM desk_policy WHERE key LIKE 'day/%' ORDER BY key DESC LIMIT 100")])


@router.post("/calendar")
def change_day(item:calendar.Override):
    return calendar.save(item)


@router.post("/fill")
async def fill(spec:tape.Range):
    return await tape.backfill(spec)


@router.get("/live/{key}")
def live(key:str,symbol:str):
    return tape.live(key,symbol)


@router.get("/sessions")
def sessions(venue:Venue):
    # Older digests predate the explicit session end. Match portfolio.load_sessions.
    return db.rows("""SELECT id,day,symbol,provider,basis,count,missing,
        json_extract(payload,'$.through') AS through,
        coalesce(json_extract(payload,'$.end'),json_extract(payload,'$.start')+
            CASE WHEN venue='FX' THEN 86400000 ELSE 22500000 END) AS session_end,
        EXISTS(SELECT 1 FROM cash_revision r WHERE r.id=market_hours.id AND blocked=1) AS disputed,
        created FROM market_hours WHERE venue=? ORDER BY day DESC,rowid DESC LIMIT 3000""",(venue,))


class SelectionReview(Input):
    registry_id: str | None = Field(default=None,pattern="^[a-f0-9]{64}$")
    selected: str = Field(pattern="^[a-f0-9]{64}$")
    reviewer: str = Field(min_length=2,max_length=80)
    rationale: str = Field(min_length=12,max_length=500)


@router.post("/sessions/resolve")
def resolve_revision(req: SelectionReview):
    from . import disputes
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return disputes.select(conn,req.selected,req.reviewer,req.rationale,providers.now(),req.registry_id)


class ReplaySignal(Input):
    source: str = Field(pattern="^[a-f0-9]{64}$")
    version: str = Field(pattern="^[a-f0-9]{64}$")
    index: int = Field(ge=0,le=1439)
    peers: list[str] = Field(default_factory=list,max_length=12)


@router.post("/cash-rules/replay")
def replay_signal(request:ReplaySignal):
    return portfolio.replay_signal(request.source,request.version,request.index,request.peers)


@router.post("/portfolio")
def portfolio_run(req:portfolio.Run):
    return portfolio.backtest(req)


@router.post("/discover")
def discover(req:portfolio.Run):
    return portfolio.select_strategy(req)


@router.get("/reports")
def reports(kind:str,venue:Venue|None=None):
    return db.rows("""SELECT id,created FROM desk_report WHERE kind=? AND
        (? IS NULL OR coalesce(json_extract(payload,'$.venue'),json_extract(payload,'$.request.venue'))=?)
        ORDER BY rowid DESC LIMIT 100""",(kind,venue,venue))


@router.get("/reports/{key}")
def report(key:str):
    return tape.saved(key)


@router.post("/forward")
def start(req:forward.Start):
    return forward.create(req)


@router.get("/forward")
def forward_accounts(venue: Venue | None = None):
    return forward.accounts(venue)


@router.post("/forward/{key}/instruction")
def stage_paper(key:str,request:forward.Instruction):
    return forward.instruct(key,request)


@router.get("/forward/{key}/replay")
def replay_account(key:str,session:str,through:int=Query(ge=1,le=2**53-1)):
    return forward.replay(key,session,through)


@router.post("/forward/{key}/halt")
def stop(key:str):
    return forward.halt(key)


@router.post("/facts")
def facts(batch:intelligence.Batch):
    return intelligence.ingest(batch)


@router.get("/facts")
def list_facts(venue:Venue,symbol:str,cutoff:int|None=None,kind:str|None=None):
    now=providers.now()
    items=intelligence.facts(venue,now if cutoff is None else min(cutoff,now),kind=kind,symbol=symbol)
    return list(intelligence.announcements(items))[:150]


@router.get("/trends")
def trends(venue:Venue,symbol:str):
    return intelligence.trends(venue,symbol,providers.now())


@router.post("/notices")
async def notices():
    return await intelligence.notices()


@router.get("/events/{key}")
def events(key:str,index:int=Query(ge=0,le=1439),clock:str="RECEIVED"):
    return intelligence.events(key,index,clock=clock)


@router.post("/screen")
async def screen(spec:intelligence.Screen, request:Request):
    if getattr(request.app.state,"desk_preview",False):
        check(spec.scope=="LOCAL","Use saved market data in preview",403)
    return await intelligence.screen(spec)


@router.post("/review")
async def analyze(req:review.Request, request:Request):
    if getattr(request.app.state,"desk_preview",False):
        check(not req.use_model,"Model requests are disabled in preview",403)
    return await review.analyze(req)


@router.get("/daily")
def daily(venue:Venue,day:str):
    return review.daily(venue,day)


@router.post("/broker/read")
async def account(venue:Venue):
    check(venue!="FX","Use the practice position viewer")
    return await broker.snapshot(venue)


@router.post("/broker/lock")
def lock():
    return broker.freeze()


@router.post("/broker/preview")
async def order_preview(req:broker.Action):
    return await broker.prepare(req)


@router.post("/broker/send")
async def submit(req:broker.Permit):
    return await broker.send(req)


@router.get("/adjust/{key}")
def adjusted(key:str,through:int,total:bool=False):
    data=history.read(key)
    check(data["venue"]!="FX" and data["basis"]=="TRADE","Only trade history supports splits")
    check(data["through"]<=through<=providers.now(),"Invalid adjustment date")
    from fractions import Fraction
    kinds=["SPLIT","RIGHTS","DIVIDEND"] if total else ["SPLIT"]
    rows=[r for kind in kinds for r in intelligence.facts(data["venue"],through,kind,data["symbol"])]
    actions={}
    for row in rows:
        effective=timestamp(row["occurs"])
        if data["through"]<=effective<=through:
            check(effective not in actions,"Conflicting split evidence",409)
            actions[effective]=row
    prices=volume=Fraction(1)
    for row in actions.values():
        values={k:int(v) for k,v in row["values"].items()}
        if row["kind"]=="SPLIT":
            factor=Fraction(values["old"],values["new"])
            prices*=factor
            volume/=factor
        elif row["kind"]=="DIVIDEND":
            prices*=1-Fraction(values["cash_paise"],values["prior_close_paise"])
        else:
            old,offered,prior=values["old"],values["offered"],values["prior_close_paise"]
            prices*=Fraction(old*prior+offered*values["price_paise"],(old+offered)*prior)
    bars=[[ms,*(round(x*prices) for x in values),round(v*volume)]
          for ms,*values,v in data["bars"]]
    check(all(min(b[1:5])>0 and max(b[1:])<2**53 for b in bars),"Adjusted values outside display range",409)
    return dict(data,bars=bars,basis="ACTION_ADJUSTED" if total else "SPLIT_ADJUSTED",
                actions=list(actions),references=[v["id"] for v in actions.values()],reference_only=True)


class Alert(Input):
    session:str = Field(pattern="^[a-f0-9]{32}$")
    symbol:str
    edge:str = Field(pattern="^(ABOVE|BELOW)$")
    price:str = Field(pattern=r"^[0-9]{1,8}(\.[0-9]{1,5})?$")


@router.post("/alerts")
def add_alert(item:Alert):
    from uuid import uuid4
    from .contracts import Instrument, units
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        session = conn.execute("SELECT * FROM market_capture WHERE id=?",(item.session,)).fetchone()
        check(session and session["state"]=="RUNNING" and item.symbol in json.loads(session["symbols"]),
              "Choose a running instrument",409)
        scale = Instrument(venue=session["venue"],symbol=item.symbol).scale
        check(conn.execute("SELECT count(*) FROM desk_alert WHERE session=? AND status='ARMED'",
                           (item.session,)).fetchone()[0]<100, "Active alert limit reached")
        key = uuid4().hex
        conn.execute("INSERT INTO desk_alert VALUES(?,?,?,?,?,?,?,'ARMED',NULL,NULL,NULL)",
                     (key,item.session,item.symbol,item.edge,units(item.price,scale),
                      session["observations"],providers.now()))
    return {"id":key}


@router.get("/alerts")
def alerts(session:str):
    return db.rows("SELECT * FROM desk_alert WHERE session=? ORDER BY status='ARMED' DESC,created DESC LIMIT 200",
                   (session,))


@router.post("/alerts/{key}/cancel")
def cancel(key:str):
    with db.transaction() as conn:
        conn.execute("UPDATE desk_alert SET status='CANCELLED' WHERE id=? AND status='ARMED'",(key,))
    return {"id":key}


@router.post("/bridge")
def bridge(spec:tape.Session, provider:str):
    return history.bridge(spec,provider)


class Unlock(Input):
    phrase:str=Field(max_length=80)


@router.post("/broker/unlock")
async def unlock(item:Unlock):
    return await broker.unlock(item.phrase)


@router.post("/daily-review")
async def daily_review(venue:Venue,day:str):
    import asyncio
    from .contracts import canonical
    data=await asyncio.to_thread(review.daily,venue,day)
    check(data["groups"],"No saved paper studies for this date",404)
    evidence={"task":"Review aggregate practice mistakes and costs, compare groups and choose one next drill. "
                     "Studies may overlap. Do not treat the totals as a portfolio or advise an order.",
              "summary":data}
    response=await review.complete({"role":"user","content":canonical(evidence)})
    return await asyncio.to_thread(tape.report,"DAILY",dict(data,**response))
