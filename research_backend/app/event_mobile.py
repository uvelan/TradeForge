"""Opt-in Telegram notifications. No browser submission of arbitrary message content."""
import asyncio
import http.client
import json
import re
import secrets
import socket
import threading
from contextlib import suppress
from time import monotonic

from fastapi import APIRouter, HTTPException, Request

from tradeforge import supervisor_lock

from .worker_lifecycle import owned_thread
from . import event_credentials as credentials
from .markets.contracts import check

router = APIRouter(prefix="/mobile")
CHANNEL = "MOBILE"
POLL_SECONDS = 2
WALL_SECONDS = 12
_transport = threading.BoundedSemaphore(1)
# Never forward arbitrary stage names, symbols, account identifiers, source URLs or reasons.
STAGES = set("""
CREATED RESERVED PARTIAL_ENTRY FILL OPEN REDUCED PARTIAL_EXIT CLOSED CANCELLED EXPIRED
REJECTED EXIT_REJECTED UNPRICED UNSETTLED SETTLED WIN_LOCK LOSS_LOCK FEED_GAP FEED_AVAILABLE
HISTORY_REVISED SEGMENT_ROTATED CAPTURE_ENABLED CAPTURE_STOPPED CORPORATE_ACTION FILING_AVAILABLE
FILING_REVISED LISTING_UPDATED MEMBERSHIP_UPDATED SECTOR_UPDATED FEATURES_READY FEATURES_BLOCKED
PAPER_BLOCKED PAPER_NO_SIGNAL PAPER_WAIT_QUOTE PAPER_EXIT_WAIT PAPER_CANCELLED
PAPER_EXPIRED PAPER_CLOSED PAPER_REDUCED PAPER_UNPRICED
ATTEMPT_LOCK PAPER_ENABLED PAPER_PAUSED PAPER_RESUMED PAPER_EMERGENCY PAPER_REBOUND
""".split())


def _guard(request):
    check(not supervisor_lock.managed() and not getattr(request.app.state, "desk_preview", False),
          "Mobile alerts require the manual local API.", 403)


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


async def _payload(request, *, saving):
    _guard(request)
    # Parse explicitly so FastAPI cannot include an invalid token in a validation response.
    try:
        buffer = bytearray()
        async for part in request.stream():
            check(len(buffer) + len(part) <= 2048, "Mobile settings request too large.", 413)
            buffer.extend(part)
        data = json.loads(buffer, object_pairs_hook=_unique)
        fields = {"revision", "consent", "bot_token", "chat_id"} if saving else {"revision"}
        if (not isinstance(data, dict) or set(data) != fields or not isinstance(data["revision"], str)
                or not re.fullmatch("[a-f0-9]{64}", data["revision"])):
            raise ValueError
        recipient = None
        if saving:
            if data["consent"] is not True:
                raise ValueError
            recipient = credentials.Recipient(data["bot_token"], data["chat_id"], secrets.token_hex(32))
        return data["revision"], recipient
    except (ValueError, TypeError, RecursionError):
        raise HTTPException(422, "Check explicit consent, bot token, private chat ID and revision.") from None


def _change(revision, recipient):
    try:
        with credentials.exclusive():
            return credentials.change(revision, recipient)
    except credentials.Conflict:
        raise HTTPException(409, "Mobile settings changed. Reload before saving.") from None
    except supervisor_lock.Busy:
        raise HTTPException(409, "Mobile delivery is busy. Retry in a moment.") from None
    except (OSError, RuntimeError, ValueError, TypeError):
        raise HTTPException(503, "Check Windows user protection and local permissions.") from None


@router.get("")
def status(request: Request):
    _guard(request)
    return credentials.status()


@router.post("/save")
async def save(request: Request):
    return await asyncio.to_thread(_change, *await _payload(request, saving=True))


@router.post("/forget")
async def forget(request: Request):
    return await asyncio.to_thread(_change, *await _payload(request, saving=False))


def _message(claim):
    event = claim["event"]
    mode = event.get("mode")
    if mode not in ("PAPER", "SYSTEM", "OBSERVATION", "RESEARCH"):
        mode = "LOCAL"
    level = event.get("severity")
    if level not in ("INFO", "WARNING", "CRITICAL"):
        level = "NOTICE"
    stage = event.get("stage")
    label = stage.replace("_", " ").capitalize() if stage in STAGES else "New local event"
    count = claim.get("count")
    group = f" · {count} updates" if type(count) is int and 1 < count <= 1_000_000 else ""
    return f"TradeForge · {mode} · {level}\n{label}{group}\nReview the local event inbox."


def _acknowledgement(response, chat_id):
    if response.status == 429:
        try:
            retry = json.loads(response.read(16385)).get("parameters", {}).get("retry_after")
        except (ValueError, AttributeError, TypeError, OSError, http.client.HTTPException):
            retry = None
        return "RATE_LIMITED", retry if type(retry) is int and 1 <= retry <= 86400 else 60
    if 400 <= response.status < 500:
        return "MOBILE_REJECTED", None
    if response.status == 200:
        body = response.read(16385)
        if len(body) <= 16384:
            receipt = json.loads(body, object_pairs_hook=_unique)
            message = receipt["result"]
            chat = message["chat"]
            if (receipt["ok"] is True and type(message["message_id"]) is int and message["message_id"] > 0
                    and chat["type"] == "private" and type(chat["id"]) is int and chat["id"] == int(chat_id)):
                return None, None
    # A missing acknowledgement is not proof that a message did not arrive.
    return "MOBILE_UNCERTAIN", None


def _send(recipient, text, valid, stop):
    """Bound even a blocked DNS operation or a reply that trickles forever."""
    if not _transport.acquire(blocking=False):
        return "MOBILE_UNAVAILABLE", None
    done, cancelled, gate = threading.Event(), threading.Event(), threading.Lock()
    deadline = monotonic() + WALL_SECONDS
    connection = None
    result = ("MOBILE_UNAVAILABLE", None)

    def exchange():
        nonlocal connection, result
        try:
            # No URL logger, proxies, redirects or automatic retries.
            connection = http.client.HTTPSConnection("api.telegram.org", timeout=5)
            connection.set_debuglevel(0)
            connection.auto_open = False
            connection.connect()
            if cancelled.is_set() or not valid():
                result = ("DELIVERY_REVOKED", None)
                return
            payload = json.dumps(dict(chat_id=int(recipient.chat_id), text=text, protect_content=True),
                                 ensure_ascii=False).encode()
            with gate:
                if cancelled.is_set() or monotonic() >= deadline or stop.is_set():
                    return
                result = ("MOBILE_UNCERTAIN", None)
            connection.request("POST", "/bot" + recipient.bot_token + "/sendMessage", body=payload,
                               headers={"Content-Type": "application/json", "Connection": "close"})
            result = _acknowledgement(connection.getresponse(), recipient.chat_id)
        except Exception:
            # Keep only the pre-send or uncertain outcome. Exceptions can contain the token.
            pass
        finally:
            if connection is not None:
                with suppress(Exception):
                    connection.close()
            _transport.release()
            done.set()

    try:
        threading.Thread(target=exchange, daemon=True, name="mobile-delivery").start()
    except RuntimeError:
        _transport.release()
        return result
    while not done.wait(.05):
        if stop.is_set() or monotonic() >= deadline:
            with gate:
                cancelled.set()
                if connection is not None:
                    with suppress(OSError, AttributeError):
                        connection.sock.shutdown(socket.SHUT_RDWR)
            break
    return result


def dispatch(stop):
    """One claim. Keep the credential lock across final authorization, delivery and acknowledgement."""
    from . import event_store

    if stop.is_set() or supervisor_lock.managed() or credentials.binding() is None:
        return
    with credentials.exclusive():
        claim = event_store.claim(CHANNEL)
        if not claim:
            return
        token = claim["token"]

        def valid():
            return (not stop.is_set() and not supervisor_lock.managed()
                    and credentials.binding() == claim["binding"] and event_store.valid(CHANNEL, token))

        try:
            recipient = credentials.load()
        except (OSError, ValueError, TypeError, RuntimeError):
            recipient = None
        if not recipient or recipient.binding != claim["binding"] or not valid():
            reason, retry = "DELIVERY_REVOKED", None
        else:
            reason, retry = _send(recipient, _message(claim), valid, stop)
        return event_store.complete(CHANNEL, token, reason is None, reason, retry_after=retry)


async def supervise(stop):
    while not stop.is_set() and not supervisor_lock.managed():
        try:
            await owned_thread(dispatch, stop)
        except Exception:
            # Storage downtime or a lost completion leaves the outbox lease
            # to expire. Never crash a position worker or log raw exceptions.
            pass
        try:
            await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
        except TimeoutError:
            pass
