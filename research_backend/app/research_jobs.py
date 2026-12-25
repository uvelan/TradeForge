"""Offline routine reconciliation on a caller-owned writer transaction.

The existing scheduler owns claims and publication. This module neither dispatches
work nor sends alerts. Delivery means one durable local receipt per intent.
"""

import json
from datetime import datetime

from . import venue_clock
from .markets.contracts import IST, canonical, check, digest

_INTENT = "RESEARCH_JOB_INTENT_V2"
_RESULT = "RESEARCH_JOB_RESULT_V2/"


def reconcile_pending(now_ms):
    """Close abandoned intents even when the scheduler no longer considers them due."""
    from . import db
    # Read candidates without a writer lock. Recheck each receipt under the
    # same lock as claim and publish. Never start a collection from recovery.
    pending = db.rows(
        """SELECT i.id FROM desk_report i WHERE i.kind=? AND i.created<=?
           AND NOT EXISTS (SELECT 1 FROM desk_report r WHERE r.kind=(? || i.id))
           ORDER BY i.created,i.id LIMIT 24""", (_INTENT, now_ms, _RESULT))
    if pending:
        with db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for item in pending:
                reconcile(conn, item["id"], now_ms)


def recent(venue):
    """Expose local publication and receipt status without exposing policy or lease tokens."""
    from . import db
    rows = db.rows(
        """SELECT id,payload FROM desk_report WHERE kind=? AND json_extract(payload,'$.venue')=?
           ORDER BY created DESC,id LIMIT 10""", (_INTENT, venue))
    jobs = []
    for row in rows:
        item = json.loads(row["payload"])
        key = row["id"]
        check(digest([_INTENT, item]) == key, "Changed routine intent", 409)
        kind = _RESULT + key
        receipt = db.one("SELECT id,payload FROM desk_report WHERE kind=?", (kind,))
        outcome = {"action": "PENDING"}
        if receipt:
            outcome = json.loads(receipt["payload"])
            check(digest([kind, outcome]) == receipt["id"], "Changed routine result", 409)
        jobs.append(dict(id=key, day=item["day"], phase=item["phase"], **outcome))
    return jobs


def intent(conn, spec, phase, now_ms):
    """Pin a settings revision and the actual venue window before collection."""
    check(phase in ("PREMARKET", "OPEN_REVIEW", "REVIEW"), "Unknown phase")
    now = datetime.fromtimestamp(now_ms // 1000, IST)
    rule, phases = venue_clock.india(conn, spec, now)
    window = next(([start, end] for name, start, end in phases if name == phase), None)
    reason = None
    if not spec.enabled:
        reason = "DISABLED"
    elif rule is None:
        reason = "UNKNOWN_CALENDAR"
    elif rule.closed:
        reason = "HOLIDAY"
    elif not window or window[0] >= window[1]:
        reason = "NO_WINDOW"
    body = dict(venue=spec.venue, day=now.date().isoformat(), phase=phase,
                revision=digest(spec.model_dump()), window=window, reason=reason)
    key = digest([_INTENT, body])
    conn.execute("INSERT OR IGNORE INTO desk_report VALUES(?,?,?,?)", (key, _INTENT, now_ms, canonical(body)))
    return key


def retry_policy(fault, attempts, now_ms, expires, deadline):
    """Return a bounded local recommendation, including while the store is offline."""
    check(fault in (None, "AUTH_EXPIRED", "RATE_LIMIT", "DISK_FULL", "STORE_UNAVAILABLE"), "Unknown fault")
    if now_ms >= deadline:
        return dict(action="SKIP", reason="MISSED_WINDOW")
    if fault == "AUTH_EXPIRED":
        return dict(action="SKIP", reason=fault)
    if now_ms < expires and not fault:
        return dict(action="WAIT", until_ms=expires)
    if attempts >= 3:
        return dict(action="SKIP", reason="RETRY_LIMIT")
    if fault:
        retry = max(expires, now_ms + 60_000)
        if retry >= deadline:
            return dict(action="SKIP", reason="RETRY_OUTSIDE_WINDOW")
        return dict(action="RETRY", reason=fault, until_ms=retry)
    return dict(action="COLLECT")


def reconcile(conn, key, now_ms, *, fault=None):
    """Check the existing claim before recommending retry, including after a crash."""
    row = conn.execute("SELECT payload,created FROM desk_report WHERE kind=? AND id=?", (_INTENT, key)).fetchone()
    check(row and now_ms >= row[1], "Missing or future routine intent", 409)
    item = json.loads(row[0])
    check(digest([_INTENT, item]) == key, "Changed routine intent", 409)
    kind = _RESULT + key
    old = conn.execute("SELECT id,payload FROM desk_report WHERE kind=?", (kind,)).fetchone()
    if old:
        body = json.loads(old[1])
        check(digest([kind, body]) == old[0], "Changed routine result", 409)
        return dict(body, id=old[0], new=False)

    venue, day, phase = item["venue"], item["day"], item["phase"]
    claim = conn.execute("SELECT receipt,expires,attempts FROM routine_claim WHERE venue=? AND day=? AND phase=?",
                         (venue, day, phase)).fetchone()
    current = conn.execute("SELECT payload FROM desk_policy WHERE key=?", ("schedule/" + venue,)).fetchone()
    if item["reason"]:
        result = dict(action="SKIP", reason=item["reason"])
    elif not current or digest(json.loads(current[0])) != item["revision"]:
        result = dict(action="SKIP", reason="SETTINGS_CHANGED")
    elif claim and claim[0]:
        published = conn.execute("SELECT kind,payload FROM desk_report WHERE id=?", (claim[0],)).fetchone()
        check(published and published[0] == "ROUTINE_" + venue, "Missing routine publication", 409)
        body = json.loads(published[1])
        check(digest([published[0], body]) == claim[0] and body["day"] == day and body["phase"] == phase,
              "Mismatched routine publication", 409)
        check(body["run_at"] <= now_ms, "Future routine publication", 409)
        if body["schedule"] != item["revision"]:
            result = dict(action="SKIP", reason="SETTINGS_CHANGED")
        elif body.get("skip") or not item["window"][0] <= body["run_at"] < item["window"][1]:
            result = dict(action="SKIP", reason="MISSED_WINDOW")
        elif "research_v2" in (body.get("failures") or {}):
            result = dict(action="SKIP", reason="RESEARCH_V2_FAILED", publication=claim[0])
        else:
            marker = "RESEARCH_LOCAL_ALERT_V2"
            payload = {"publication": claim[0]}
            inserted = conn.execute("INSERT OR IGNORE INTO desk_report VALUES(?,?,?,?)",
                                    (digest([marker, payload]), marker, now_ms, canonical(payload)))
            result = (dict(action="DELIVERED", publication=claim[0]) if inserted.rowcount
                      else dict(action="SKIP", reason="ALREADY_DELIVERED"))
    elif now_ms < item["window"][0]:
        return dict(action="WAIT", until_ms=item["window"][0])
    else:
        result = retry_policy(fault, claim[2] if claim else 0, now_ms, claim[1] if claim else 0, item["window"][1])
        if result["action"] != "SKIP":
            return result
    receipt = digest([kind, result])
    conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (receipt, kind, now_ms, canonical(result)))
    return dict(result, id=receipt, new=True)
