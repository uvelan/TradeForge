"""Local read-only Upstox setup. Status never returns the bearer token."""
from fastapi import APIRouter, HTTPException, Request

from .. import db
from . import kite, kite_store, providers as p, sources, store
from .contracts import check, digest, timestamp, units

router = APIRouter(prefix="/upstox")
RELIANCE = {venue: venue + "_EQ|INE002A01018" for venue in ("NSE", "BSE")}


def editable():
    check(p.upstox_source() != "environment", "The server manages the Upstox token.", 409)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        store.expire(conn, p.now())
        active = conn.execute("SELECT 1 FROM market_capture WHERE state='RUNNING' AND provider='UPSTOX'").fetchone()
        check(not active, "Stop the Upstox recording before changing the token.", 409)


def status(request):
    token = p.env("UPSTOX_ACCESS_TOKEN")
    result = getattr(request.app.state, "upstox_result", None)
    if not (token and result and result.get("identity") == digest([token])
            and 0 <= p.now() - result["at"] < kite.CHECK_TTL_MS):
        result = {}
    return dict(source=p.upstox_source(), configured=bool(token),
                can_remember=kite_store.path("Upstox") is not None,
                checked_at=result.get("at"), venues=result.get("venues", {}),
                quotes=result.get("quotes", {}))


@router.get("/status")
async def current(request: Request):
    check(not getattr(request.app.state, "desk_preview", False), "Offline preview", 403)
    return status(request)


def replace(request, credentials, remember):
    editable()
    try:
        if remember:
            kite_store.save(credentials)
        else:
            kite_store.forget(upstox=True)
    except OSError:
        raise HTTPException(503, "Could not update the Windows token store. Check local permissions.") from None
    p._upstox = credentials
    p._upstox_source = ("windows" if remember else "session") if credentials else None
    request.app.state.upstox_result = None
    return status(request)


@router.post("/credentials")
async def configure(request: Request):
    values = await kite.payload(request, "Upstox", 8192)
    remember = values.pop("remember", False)
    check(type(remember) is bool, "Invalid storage choice.")
    try:
        credentials = kite_store.UpstoxToken.model_validate(values)
    except ValueError:
        raise HTTPException(422, "Paste the full Upstox token without the Bearer prefix.") from None
    return replace(request, credentials, remember)


@router.post("/forget")
async def forget(request: Request):
    return replace(request, None, False)


def sample(row, received):
    """Confirm read access only. Never adjust timestamps on the market data feed."""
    try:
        price = units(row.get("last_price"), 100)
        observed = timestamp(row.get("timestamp"))
        trade = row.get("last_trade_time")
        if trade is not None:
            if not str(trade).isascii() or not str(trade).isdigit() or len(str(trade)) != 13:
                return None
            trade = int(trade)
            if trade > min(received, observed):
                return None
        # Match the monitor's five-second clock tolerance only when the actual
        # last trade is independently timestamped and already in the past.
        ahead = max(0, observed - received)
        if ahead > 5000 or (ahead and trade is None):
            return None
        return dict(price_paise=price, traded_at=trade, ahead_ms=ahead)
    except HTTPException:
        return None


@router.post("/check")
async def verify(request: Request):
    token = sources.token()
    pending = {}
    request.app.state.upstox_result = pending
    p.throttle("upstox.check", 1000)
    quotes = await sources.fetch("/v2/market-quote/quotes", {"instrument_key": ",".join(RELIANCE.values())})
    check(request.app.state.upstox_result is pending and token == p.env("UPSTOX_ACCESS_TOKEN"),
          "Upstox settings changed. Check again.", 409)
    check(isinstance(quotes, dict), "Invalid Upstox quote response.", 502)
    now = p.now()
    samples = {}
    for venue, key in RELIANCE.items():
        row = quotes.get(venue + "_EQ:RELIANCE")
        if (isinstance(row, dict) and row.get("symbol") == "RELIANCE"
                and row.get("instrument_token") == key and (value := sample(row, now))):
            samples[venue] = value
    venues = {venue: "available" if venue in samples else "no_quote" for venue in RELIANCE}
    pending.update(identity=digest([token]), at=now, venues=venues, quotes=samples)
    return status(request)
