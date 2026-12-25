"""Local, browser-bound Kite Connect sign-in. Never return a broker token."""
import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

from .. import db
from . import kite_store, providers as p, safety, store
from .contracts import IST, check, timestamp, units

router = APIRouter(prefix="/kite")
VENUES = ("NSE", "BSE")
COOKIE = "tf_kite_browser"
TTL = 300
CHECK_TTL_MS = 5 * 60 * 1000


def cookie_path(request: Request) -> str:
    return (request.scope.get("root_path") or "").rstrip("/") + "/api/markets/kite"


def editable():
    check(p.kite_source() != "environment", "Kite credentials are managed by the server environment.", 409)


def idle():
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        store.expire(conn, p.now())
        active = conn.execute("SELECT 1 FROM market_capture WHERE state='RUNNING' AND venue!='FX'").fetchone()
    check(not active, "Stop the Indian recording before changing Kite credentials.", 409)
    check(not safety.monitor.task or safety.monitor.task.done(), "Stop the Kite account monitor first.", 409)


async def payload(request, provider="Kite", limit=4096):
    # FastAPI's standard validation response can echo invalid secret fields.
    try:
        body = bytearray()
        async for chunk in request.stream():
            check(len(body) + len(chunk) <= limit, f"{provider} request too large.", 413)
            body.extend(chunk)
        value = json.loads(body)
        check(isinstance(value, dict), f"Invalid {provider} request.", 422)
        return value
    except (ValueError, RecursionError):
        raise HTTPException(422, f"Invalid {provider} request.") from None


def reset(request):
    request.app.state.kite_attempt = None
    request.app.state.kite_result = None
    request.app.state.kite_connection = None
    p._token = ""
    p._token_expiry = None


def status(request):
    key, secret, user = (p.env(k) for k in ("KITE_API_KEY", "KITE_API_SECRET", "KITE_USER_ID"))
    session = p.configured("NSE")
    # A random UI revision, independent of the user ID, API key and access token.
    # Re-signing in (even to the same account) invalidates cached broker data.
    if session and not getattr(request.app.state, "kite_connection", None):
        request.app.state.kite_connection = secrets.token_hex(12)
    connection = request.app.state.kite_connection if session else None
    result = getattr(request.app.state, "kite_result", None)
    if not session or not result or result.get("at") is None or result["identity"] != p.identity("NSE"):
        result = {}
    venues = result.get("venues", {})
    if result and not 0 <= p.now() - result["at"] < CHECK_TTL_MS:
        venues = {}
    return dict(source=p.kite_source(), connection=connection, can_remember=kite_store.path() is not None,
                can_login=bool(key and secret and user), session=session,
                expired=bool(p._token_expiry and p.now() >= p._token_expiry),
                expires_at=p._token_expiry if session else None,
                checked_at=result.get("at"), venues=venues)


@router.get("/status")
async def current(request: Request):
    check(not getattr(request.app.state, "desk_preview", False), "Offline preview", 403)
    return status(request)


@router.post("/credentials")
async def configure(request: Request):
    values = await payload(request)
    remember = values.pop("remember", False)
    check(type(remember) is bool, "Invalid storage choice.")
    try:
        credentials = kite_store.Credentials.model_validate(values)
    except ValueError:
        raise HTTPException(422, "Check the Kite API key, secret and Zerodha client ID.") from None
    editable()
    idle()
    try:
        if remember:
            kite_store.save(credentials)
        else:
            kite_store.forget()
    except OSError:
        raise HTTPException(503, "Windows credential storage unavailable. Check local permissions.") from None
    reset(request)
    p._kite = credentials
    p._kite_source = "windows" if remember else "session"
    return status(request)


@router.post("/forget")
async def forget(request: Request):
    editable()
    idle()
    try:
        kite_store.forget()
    except OSError:
        raise HTTPException(503, "Could not remove the saved credentials.") from None
    reset(request)
    p._kite = p._kite_source = None
    return status(request)


@router.post("/disconnect")
async def disconnect(request: Request):
    idle()
    reset(request)
    return status(request)


@router.post("/login")
async def begin(request: Request, response: Response):
    idle()
    check(status(request)["can_login"], "Configure the API key, secret and Zerodha client ID first.", 409)
    state, browser = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    request.app.state.kite_attempt = (state, browser, p.now() + TTL * 1000)
    response.set_cookie(COOKIE, browser, max_age=TTL, httponly=True, samesite="lax", path=cookie_path(request))
    return {"url": "https://kite.zerodha.com/connect/login?" + urlencode({
        "v": 3, "api_key": p.env("KITE_API_KEY"), "redirect_params": urlencode({"tf_kite": state})
    })}


async def exchange(token):
    key, secret, user = (p.env(k) for k in ("KITE_API_KEY", "KITE_API_SECRET", "KITE_USER_ID"))
    checksum = hashlib.sha256((key + token + secret).encode()).hexdigest()
    try:
        async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False) as client:
            response = await client.post(p.KITE + "/session/token", headers={"X-Kite-Version": "3"},
                                         data={"api_key": key, "request_token": token, "checksum": checksum})
            response.raise_for_status()
            body = response.json()
            data = body["data"]
            check(body["status"] == "success" and data["user_id"] == user, "Kite account mismatch.", 403)
            access = data["access_token"]
            check(isinstance(access, str) and re.fullmatch(r"[A-Za-z0-9_-]+", access),
                  "Invalid Kite session.", 403)
            return access
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(403, "Kite sign-in failed. Start a new sign-in.") from None


@router.post("/session")
async def finish(request: Request, response: Response):
    values = await payload(request)
    state, browser = values.get("state"), request.cookies.get(COOKIE, "")
    attempt = getattr(request.app.state, "kite_attempt", None)
    check(isinstance(attempt, tuple) and p.now() < attempt[2] and isinstance(state, str) and state.isascii() and browser.isascii()
          and secrets.compare_digest(state, attempt[0]) and secrets.compare_digest(browser, attempt[1]),
          "This sign-in expired or belongs to another tab. Sign in again.", 403)
    # Consume before network I/O. A new login or credential change also cancels this exchange.
    pending = object()
    request.app.state.kite_attempt = pending
    response.delete_cookie(COOKIE, path=cookie_path(request), httponly=True, samesite="lax")
    token = values.get("request_token")
    check(isinstance(token, str) and re.fullmatch(r"[a-zA-Z0-9_-]{6,180}", token),
          "Kite sign-in was cancelled or the request token is missing.", 400)
    idle()
    access = await exchange(token)
    check(request.app.state.kite_attempt is pending, "Kite sign-in was superseded.", 409)
    idle()
    reset(request)
    now = datetime.fromtimestamp(p.now() / 1000, IST)
    cutoff = now.replace(hour=6, minute=0, second=0, microsecond=0)
    if cutoff <= now:
        cutoff += timedelta(days=1)
    p._token_expiry = int(cutoff.timestamp() * 1000)
    p._token = access
    connection = status(request)["connection"]
    # A valid login and a successful quote probe are separate facts.
    try:
        return await verify(request)
    except HTTPException as exc:
        if exc.status_code in (429, 502, 503) and status(request)["connection"] == connection:
            return dict(status(request), probe_failed=True)
        raise


def quote_available(quote, received):
    # A prior close is useful outside market hours. Missing and future prices
    # cannot establish access even if the broker supplied a timestamp field.
    if not isinstance(quote, dict):
        return False
    try:
        units(quote.get("last_price"), 100)
        return timestamp(quote.get("timestamp"), IST) <= received
    except HTTPException:
        return False


@router.post("/check")
async def verify(request: Request):
    check(p.configured("NSE"), "Sign in at Kite first.", 409)
    identity = p.identity("NSE")
    result = dict(identity=identity)
    request.app.state.kite_result = result
    venues = None
    try:
        async with p.client("NSE") as client:
            profile = await p.get(client, "/user/profile")
            if p.env("KITE_USER_ID") and profile["user_id"] != p.env("KITE_USER_ID"):
                if identity == p.identity("NSE"):
                    p._token = ""
                raise HTTPException(403, "Kite account mismatch.")
            enabled = profile["exchanges"]
            check(isinstance(enabled, list), "Kite exchange information unavailable.", 502)
            venues = {v: "disabled" if v not in enabled else "unknown" for v in VENUES}
            samples = [("i", v + ":RELIANCE") for v in VENUES if v in enabled]
            if samples:
                p.throttle("kite-quote", 1050)
                quotes = await p.get(client, "/quote", samples)
                check(isinstance(quotes, dict), "Kite quote response unavailable.", 502)
                for v in VENUES:
                    if v in enabled:
                        quote = quotes.get(v + ":RELIANCE")
                        venues[v] = "available" if quote_available(quote, p.now()) else "no_quote"
    except HTTPException as exc:
        if not p.configured("NSE"):
            raise HTTPException(403, "Kite session invalid. Sign in again.") from None
        if exc.status_code != 403 or venues is None:
            raise
        venues = {v: "denied" if v in enabled else "disabled" for v in VENUES}
    check(identity == p.identity("NSE") and request.app.state.kite_result is result,
          "Session changed. Recheck Kite.", 409)
    result.update(at=p.now(), venues=venues)
    return status(request)
