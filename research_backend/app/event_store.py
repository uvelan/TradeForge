"""Durable local timeline and transactional notification outbox. No network dispatch here."""
import json
import logging
import re
import sqlite3
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field, model_validator

from tradeforge import supervisor_lock

from . import db, ops_policy
from .markets import providers
from .markets.contracts import Input, canonical, check, digest, valid_symbol

log = logging.getLogger(__name__)
PREFIX = "EVENT_V1/"
TIMELINE = PREFIX + "item/"
CHANNELS = ("DESKTOP", "MOBILE")
LEASE_MS = 45_000
RATE_MS = 1_000
BACKOFF_MS = (5_000, 30_000)
GROUP_MS = 30_000
GROUP_MAX = 5
MAX_SEQ = 2**53 - 1
Severity = Literal["INFO", "WARNING", "CRITICAL"]
Code = Annotated[str, Field(pattern="^[A-Z][A-Z0-9_]{0,63}$")]
Key = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]


class Preferences(Input):
    revision: int = Field(ge=0, le=MAX_SEQ)
    desktop: bool = False
    mobile: bool = False
    binding: Key | None = None
    stages: list[Code] = Field(default_factory=list, max_length=128)
    symbols: list[str] = Field(default_factory=list, max_length=64)
    severities: list[Severity] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def filters(self):
        if any(not valid_symbol("NSE", s) for s in self.symbols):
            raise ValueError("Invalid notification symbol")
        for values in (self.stages, self.symbols, self.severities):
            if len(set(values)) != len(values):
                raise ValueError("Duplicate notification filter")
        return self


class _Event(Input):
    key: Key
    stage: Code
    severity: Severity
    mode: Literal["PAPER", "OBSERVATION", "RESEARCH", "SYSTEM"]
    at_ms: int = Field(ge=0, le=MAX_SEQ)
    venue: Literal["NSE", "BSE", "FX"] | None
    symbol: str | None
    reason: Code | None
    lesson: str | None = Field(max_length=96, pattern=r"^[a-z][a-z0-9_-]*(\.[a-z0-9_-]+)+$")

    @model_validator(mode="after")
    def scope(self):
        if self.symbol is not None and not valid_symbol(self.venue, self.symbol):
            raise ValueError("Invalid event symbol")
        return self


def _get(conn, key):
    row = conn.execute("SELECT payload FROM desk_policy WHERE key=?", (PREFIX + key,)).fetchone()
    return json.loads(row[0]) if row else None


def _put(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)", (PREFIX + key, canonical(value)))


def _immutable(conn, kind, now, value):
    pin = digest([kind, value])
    conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (pin, kind, now, canonical(value)))
    return pin


def _verified(pin, kind, raw):
    value = json.loads(raw)
    check(digest([kind, value]) == pin, "Event evidence mismatch", 409)
    return value


def _binding():
    # A missing, locked or unsupported recipient store cannot block a paper transaction.
    try:
        from . import event_credentials
        binding = event_credentials.binding()
        if isinstance(binding, str) and re.fullmatch("[a-f0-9]{64}", binding):
            return binding
    except Exception as exc:
        log.warning("Notification recipient binding unavailable (%s)", type(exc).__name__)
    return None


def _saved_preferences(conn):
    # A mutable pointer alone is not consent. Check against the newest immutable
    # revision even after a restore, relocation or accidental rollback.
    seq = "rowid" if isinstance(conn, sqlite3.Connection) else "_tf_rowid"
    kind = PREFIX + "preferences"
    row = conn.execute(f"SELECT id,payload FROM desk_report WHERE kind=? ORDER BY {seq} DESC LIMIT 1",
                       (kind,)).fetchone()
    head = conn.execute("SELECT payload FROM desk_policy WHERE key=?", (kind,)).fetchone()
    if not row and not head:
        return Preferences(revision=0).model_dump()
    if row:
        try:
            record = _verified(row[0], kind, row[1])
            saved = Preferences.model_validate(record["settings"])
            if head and json.loads(head[0]) == row[0] and record["profile"] == ops_policy.identity():
                return saved.model_dump()
            return Preferences(revision=saved.revision+1).model_dump()
        except (HTTPException, ValueError, KeyError, TypeError, RecursionError) as exc:
            log.warning(
                "Notification preferences evidence invalid; using repair revision (%s)",
                type(exc).__name__,
            )
    # Keep external channels off until an operator saves a fresh, verified revision.
    repair = int(digest([row[0] if row else None, "settings-repair"])[:13], 16)
    return Preferences(revision=repair).model_dump()


def _preferences(conn, *, expose_binding=False):
    prefs = _saved_preferences(conn)
    binding = _binding() if expose_binding or prefs["mobile"] else None
    pin = digest([PREFIX, binding]) if binding else None
    if prefs["mobile"] and (not pin or pin != prefs["binding"]):
        prefs["mobile"] = False
        if expose_binding:
            # Invalidate stale forms without revoking independent desktop consent.
            prefs["revision"] += 1
    prefs["binding"] = pin
    return prefs, binding


def get_preferences():
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return _preferences(conn, expose_binding=True)[0]


def save_preferences(req: Preferences):
    from . import event_credentials

    req = Preferences.model_validate(req.model_dump())
    # Same lock order as dispatch. A concurrent send must finish before a change can be acknowledged.
    try:
        with event_credentials.exclusive(), db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            previous, binding = _preferences(conn, expose_binding=True)
            check(req.revision == previous["revision"], "Reload notification settings before saving", 409)
            check(not req.mobile or (binding and previous["binding"] == req.binding),
                  "Configure and confirm the current mobile recipient", 409)
            prefs = dict(req.model_dump(), revision=req.revision + 1, binding=previous["binding"])
            record = dict(profile=ops_policy.identity(), settings=prefs)
            pin = _immutable(conn, PREFIX+"preferences", providers.now(), record)
            _put(conn, "preferences", pin)
            return prefs
    except supervisor_lock.Busy:
        raise HTTPException(409, "Delivery in progress. Reload settings before retrying") from None


def _selected(prefs, event):
    return all(not prefs[plural] or event[field] in prefs[plural] for plural, field in
               (("stages", "stage"), ("symbols", "symbol"), ("severities", "severity")))


def _ready_key(job):
    # Critical notices are never queued behind an informational burst.
    priority = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}[job["severity"]]
    return f"due/{job['channel']}/{priority}/{job['next_ms']:016d}/{job['seq']:016d}"


def _save_job(conn, job):
    _put(conn, "job/" + job["id"], job)
    # An old queued or leased pointer must never override a later acknowledgement.
    _immutable(conn, PREFIX+"attempt/"+job["id"], providers.now(),
               dict(_public(job), seq=job["seq"], proof=digest(job)))
    if job["state"] in ("QUEUED", "RETRY", "SENDING"):
        _put(conn, _ready_key(job), job["id"])


def _trusted_job(conn, identity):
    if not isinstance(identity, str) or not re.fullmatch("[a-f0-9]{64}", identity):
        return None
    seq = "rowid" if isinstance(conn, sqlite3.Connection) else "_tf_rowid"
    kind = PREFIX + "attempt/" + identity
    row = conn.execute(f"SELECT id,payload FROM desk_report WHERE kind=? ORDER BY {seq} DESC LIMIT 1",
                       (kind,)).fetchone()
    try:
        job = _get(conn, "job/" + identity)
        if (row and isinstance(job, dict) and job.get("id") == identity
                and _verified(row[0], kind, row[1])["proof"] == digest(job)):
            return job
    except (HTTPException, ValueError, KeyError, TypeError, RecursionError) as exc:
        log.warning(
            "Notification delivery evidence invalid for %s (%s)",
            identity[:12],
            type(exc).__name__,
        )
    return None


def _remove_due(conn, job):
    conn.execute("DELETE FROM desk_policy WHERE key=?", (PREFIX + _ready_key(job),))


def _delivery(conn, event, channel, prefs, now):
    identity = digest([PREFIX, channel, event["key"]])
    if channel == "INBOX":
        return dict(channel=channel, id=identity, state="DELIVERED", attempts=0, reason=None)
    if not prefs[channel.lower()] or not _selected(prefs, event):
        state = "FILTERED" if prefs[channel.lower()] else "DISABLED"
        return dict(channel=channel, id=identity, state=state, attempts=0, reason=None)
    # Coalesce only identical, unclaimed informational deliveries. All timeline rows survive.
    binding = prefs["binding"] if channel == "MOBILE" else None
    if event["severity"] == "INFO":
        fields = [event[k] for k in ("mode", "stage", "venue", "symbol", "reason", "lesson")]
        group = "group/" + digest([channel, fields])
        try:
            first = _get(conn, group)
        except (ValueError, TypeError, RecursionError):
            first = None
        if first:
            job = _trusted_job(conn, first)
            if (job and job["state"] == "QUEUED" and job["revision"] == prefs["revision"]
                    and job["channel"] == channel and job["group"] == group
                    and job["binding"] == binding and job["count"] < GROUP_MAX
                    and 0 <= now - job["created"] < GROUP_MS):
                job["count"] += 1
                _save_job(conn, job)
                return dict(channel=channel, id=first)
        _put(conn, group, identity)
    job = dict(id=identity, channel=channel, created=now, next_ms=now, count=1,
               group=group if event["severity"] == "INFO" else None,
               seq=event["seq"], severity=event["severity"], state="QUEUED",
               attempts=0, reason=None, binding=binding, revision=prefs["revision"])
    _save_job(conn, job)
    return dict(channel=channel, id=identity)


def _kind(seq):
    return TIMELINE + f"{seq:016d}"


def _latest(conn):
    row = conn.execute("""SELECT kind FROM desk_report WHERE kind BETWEEN ? AND ?
                           ORDER BY kind DESC LIMIT 1""", (_kind(1), _kind(MAX_SEQ))).fetchone()
    return int(row[0][len(TIMELINE):]) if row else 0


def _read(conn, seq):
    kind = _kind(seq)
    row = conn.execute("SELECT id,payload FROM desk_report WHERE kind=?", (kind,)).fetchone()
    check(row, "Event missing", 409)
    return _verified(row[0], kind, row[1])


def emit(conn, *, key, stage, severity, mode, at_ms, venue=None, symbol=None, reason=None, lesson=None):
    """Call inside the domain writer transaction. Never commit or contact a transport here."""
    check(conn.in_transaction and getattr(conn, "locked", True), "A writer transaction is required", 409)
    if isinstance(conn, sqlite3.Connection):
        check(not conn.execute("PRAGMA query_only").fetchone()[0], "A writer transaction is required", 409)
    event = _Event(key=key, stage=stage, severity=severity, mode=mode, at_ms=at_ms,
                   venue=venue, symbol=symbol, reason=reason, lesson=lesson).model_dump()
    # BEGIN IMMEDIATE and the PostgreSQL adapter's writer lock serialize sequence assignment.
    kind = PREFIX + "key/" + event["key"]
    prior = conn.execute("SELECT id,payload FROM desk_report WHERE kind=?", (kind,)).fetchone()
    if prior:
        seq = _verified(prior[0], kind, prior[1])["seq"]
        event["seq"] = seq
        check(event == _read(conn, seq)["event"], "Event key already binds different evidence", 409)
        return event
    now = providers.now()
    event["seq"] = _latest(conn) + 1
    prefs, _ = _preferences(conn)
    deliveries = [_delivery(conn, event, channel, prefs, now) for channel in ("INBOX", *CHANNELS)]
    envelope = dict(event=event, deliveries=deliveries)
    if lesson:
        from . import method_catalog
        envelope["lesson_ref"] = method_catalog.pin(conn,lesson,now)
    _immutable(conn, _kind(event["seq"]), now, envelope)
    _immutable(conn, kind, now, {"seq": event["seq"]})
    return event


def _reason(job, prefs):
    if job["channel"] == "MOBILE" and job["binding"] != prefs["binding"]:
        return "BINDING_CHANGED"
    if not prefs[job["channel"].lower()] or job["revision"] != prefs["revision"]:
        return "DELIVERY_REVOKED"
    return None


def _public(job):
    return {k: job[k] for k in ("channel", "id", "state", "attempts", "reason")}


def _expired(job):
    if job["channel"] == "MOBILE":
        return "FAILED", "MOBILE_UNCERTAIN"
    return ("FAILED" if job["attempts"] > len(BACKOFF_MS) else "RETRY"), "LEASE_EXPIRED"


def _view(conn, link, prefs, now):
    if "state" in link:
        return link
    job = _trusted_job(conn, link["id"])
    if not job or job["channel"] != link["channel"]:
        return dict(link, state="FAILED", reason="DELIVERY_EVIDENCE_INVALID", attempts=0)
    if job["state"] in ("QUEUED", "RETRY", "SENDING"):
        revoked = _reason(job, prefs)
        if revoked:
            job.update(state="SUPERSEDED", reason=revoked)
        elif job["state"] == "SENDING" and now >= job["expires_ms"]:
            job["state"], job["reason"] = _expired(job)
    return _public(job)


def page(after=0, limit=50, through=None):
    check(type(after) is int and 0 <= after <= MAX_SEQ and type(limit) is int and 1 <= limit <= 500,
          "Invalid timeline cursor or page size")
    with db.transaction() as conn:
        conn.execute("BEGIN")
        latest = _latest(conn)
        end = latest if through is None else through
        check(type(end) is int and 0 <= after <= end <= latest, "Timeline cursor unavailable", 409)
        prefs, _ = _preferences(conn)
        now = providers.now()
        items = []
        for pin, kind, raw in conn.execute("""SELECT id,kind,payload FROM desk_report
            WHERE kind BETWEEN ? AND ? ORDER BY kind LIMIT ?""", (_kind(after+1), _kind(end), limit)):
            row = _verified(pin, kind, raw)
            event = row["event"]
            check(event["seq"] == after+len(items)+1, "Timeline gap", 409)
            items.append(dict(event, deliveries=[_view(conn, link, prefs, now) for link in row["deliveries"]]))
        check(len(items) == min(limit, end-after), "Timeline truncated", 409)
        return dict(items=items, latest=latest, through=end)


def _channel(channel):
    check(channel in CHANNELS, "Unknown active channel")


def _due(conn, channel, now):
    for priority in range(3):
        prefix = PREFIX + f"due/{channel}/{priority}/"
        for key, raw in conn.execute("""SELECT key,payload FROM desk_policy WHERE key BETWEEN ? AND ?
                ORDER BY key LIMIT 32""", (prefix, prefix+f"{now:016d}/9999999999999999")).fetchall():
            try:
                job = _trusted_job(conn, json.loads(raw))
            except (ValueError, TypeError, RecursionError):
                job = None
            if not (job and job["channel"] == channel and PREFIX+_ready_key(job) == key
                    and job["state"] in ("QUEUED", "SENDING", "RETRY")):
                conn.execute("DELETE FROM desk_policy WHERE key=?", (key,))
                continue
            yield job


def _remove_token(conn, channel, token):
    if isinstance(token, str) and re.fullmatch("[0-9a-f]{32}", token):
        conn.execute("DELETE FROM desk_policy WHERE key=?", (PREFIX + "token/" + channel + "/" + token,))


def _cleanup_tokens(conn, channel, now, *, keep=None, limit=64):
    """Remove expired, orphaned, or non-replayable token pointers in bounded batches."""
    prefix = PREFIX + f"token/{channel}/"
    rows = conn.execute(
        """SELECT key,payload FROM desk_policy WHERE key BETWEEN ? AND ?
           ORDER BY key LIMIT ?""",
        (prefix, prefix + "~", limit),
    ).fetchall()
    for key, raw in rows:
        tok = key[len(prefix):]
        if tok == keep:
            continue
        try:
            link = json.loads(raw)
        except (ValueError, TypeError, RecursionError):
            conn.execute("DELETE FROM desk_policy WHERE key=?", (key,))
            continue
        job = _trusted_job(conn, link.get("id")) if isinstance(link, dict) else None
        if (not job or job.get("token") != tok or job["channel"] != channel
                or now >= job["expires_ms"]
                or (job["state"] != "SENDING" and "result" not in job)):
            conn.execute("DELETE FROM desk_policy WHERE key=?", (key,))


def claim(channel):
    """Reserve one delivery. The channel worker must recheck valid() just before sending."""
    _channel(channel)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = providers.now()
        _cleanup_tokens(conn, channel, now)
        if now < (_get(conn, "rate/"+channel) or 0):
            return None
        prefs, binding = _preferences(conn)
        for job in _due(conn, channel, now):
            _remove_due(conn, job)
            old_token = job.get("token")
            revoked = _reason(job, prefs)
            if revoked:
                job.update(state="SUPERSEDED", reason=revoked)
            elif job["state"] == "SENDING":
                job["state"], job["reason"] = _expired(job)
            if job["state"] in ("SUPERSEDED", "FAILED"):
                _remove_token(conn, channel, old_token)
                _save_job(conn, job)
                continue
            envelope = _read(conn, job["seq"])
            check(dict(channel=channel, id=job["id"]) in envelope["deliveries"],
                  "Channel and event mismatch", 409)
            _remove_token(conn, channel, old_token)
            job.update(state="SENDING", attempts=job["attempts"]+1, token=uuid4().hex,
                       next_ms=now+LEASE_MS, expires_ms=now+LEASE_MS, reason=None, claimed_ms=now)
            _put(conn, "rate/"+channel, now + RATE_MS)
            _put(conn, "token/"+channel+"/"+job["token"], dict(id=job["id"]))
            _save_job(conn, job)
            return dict(id=job["id"], token=job["token"], attempts=job["attempts"],
                        channel=channel, expires_ms=job["expires_ms"], count=job["count"],
                        binding=binding if channel == "MOBILE" else None, event=envelope["event"])


def _lease(conn, channel, token):
    if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{32}", token):
        return None
    try:
        link = _get(conn, "token/"+channel+"/"+token)
    except (ValueError, TypeError, RecursionError):
        return None
    if isinstance(link, dict):
        job = _trusted_job(conn, link.get("id"))
        if job and job.get("token") == token and job["channel"] == channel:
            return job


def valid(channel, token):
    _channel(channel)
    with db.transaction() as conn:
        conn.execute("BEGIN")
        job = _lease(conn, channel, token)
        return bool(job and job["state"] == "SENDING"
                    and job["claimed_ms"] <= providers.now() < job["expires_ms"]
                    and not _reason(job, _preferences(conn)[0]))


FAILURES = {"DESKTOP": {"PERMISSION_DENIED", "UNAVAILABLE", "DELIVERY_FAILED"},
            "MOBILE": {"MOBILE_DISABLED", "BINDING_CHANGED", "DELIVERY_REVOKED", "MOBILE_UNAVAILABLE",
                       "MOBILE_REJECTED", "RATE_LIMITED", "MOBILE_UNCERTAIN", "DELIVERY_FAILED"}}
TERMINAL = {"PERMISSION_DENIED", "MOBILE_DISABLED", "MOBILE_REJECTED", "MOBILE_UNCERTAIN"}


def complete(channel, token, success, reason=None, *, retry_after=None):
    """Acknowledge once. Persist codes only, never response bodies or exception text."""
    _channel(channel)
    check(type(success) is bool, "Expected an explicit delivery result")
    if retry_after is not None:
        check(not success and reason == "RATE_LIMITED" and type(retry_after) is int
              and 1 <= retry_after <= 86400, "Invalid retry interval")
    code = reason if isinstance(reason, str) and reason in FAILURES[channel] else "DELIVERY_FAILED"
    result = [success, None if success else code, retry_after]
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        job = _lease(conn, channel, token)
        check(job, "Unknown or superseded delivery lease", 409)
        if job["state"] != "SENDING":
            check(job.get("result") == result, "Conflicting delivery result", 409)
            return _public(job)
        now = providers.now()
        check(job["claimed_ms"] <= now < job["expires_ms"], "Delivery lease expired", 409)
        _remove_due(conn, job)
        revoked = _reason(job, _preferences(conn)[0])
        if revoked or (not success and code in ("DELIVERY_REVOKED", "BINDING_CHANGED")):
            job.update(state="SUPERSEDED", reason=revoked or code)
        elif success:
            job.update(state="DELIVERED", reason=None)
        else:
            if retry_after:
                _put(conn, "rate/"+channel, now + retry_after*1000)
            if code in TERMINAL or job["attempts"] > len(BACKOFF_MS):
                job.update(state="FAILED", reason=code)
            else:
                delay = max(BACKOFF_MS[job["attempts"]-1], (retry_after or 0)*1000)
                job.update(state="RETRY", reason=code, next_ms=now+delay)
        job["result"] = result
        _save_job(conn, job)
        # Retain completed tokens during their lease window for idempotent replay;
        # prune expired, orphaned, or non-replayable token pointers.
        _cleanup_tokens(conn, channel, now, keep=token)
        return _public(job)
