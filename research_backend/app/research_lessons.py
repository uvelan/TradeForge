"""Blind cash exercises. Public attempts expose no session keys, labels or future bars."""
import json
import secrets
from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from . import db
from .markets import history, providers, research_lab
from .markets.company_evidence import Digest, Venue
from .markets.contracts import Input, canonical, check, digest

router = APIRouter(prefix="/practice-v2")
PREFIX = "CASH_LESSON_V2/"
ANSWER = "CASH_RESPONSE_V2/"


class Answer(Input):
    side: Literal["BUY", "SELL", "ABSTAIN"]
    trigger: str = Field(max_length=120)
    invalidation: str = Field(max_length=120)
    risk: int = Field(ge=0, le=1_000_000)
    cost: int = Field(ge=0, le=1_000_000)


def _exercise(venue, source):
    if source == "saved":
        # Do not accept a client-selected revision or index into someone else's exercise.
        candidates = db.rows(
            """SELECT h.id FROM market_hours h LEFT JOIN cash_revision r USING(id)
               WHERE h.venue=? AND h.basis='TRADE' AND coalesce(r.blocked,0)=0 AND h.missing=0
               ORDER BY h.day DESC,h.id LIMIT 50""", (venue,))
        for candidate in candidates:
            session = history.read(candidate["id"])
            bars = session["bars"][:46]
            if (session["venue"] == venue and session["scale"] == 100 and len(bars) == 46
                    and all(b[0] == session["start"] + i*60000 for i, b in enumerate(bars))):
                return bars, candidate["id"]
        check(False, "No eligible saved session with 46 consecutive minutes", 404)
    direction = -1 if source == "short" else 1
    bars = []
    for n in range(46):
        close = 10000 if n < 29 else 10000 + direction * (50 + max(0,n-30)*4)
        if n == 45 and source == "loss":
            close = 9950
        volume = 5000 if n == 29 and source != "thin" else 1000
        bars.append([n*60000, close, close+5, close-5, close, volume])
    return bars, digest(["synthetic", bars])


def _load(conn, key):
    row = conn.execute("SELECT payload FROM desk_policy WHERE key=?", (PREFIX + key,)).fetchone()
    check(row, "Unknown lesson", 404)
    value = json.loads(row[0])
    check(digest(value) == key, "Lesson revision changed", 409)
    return value


def _prior(conn, key):
    row = conn.execute("SELECT id,payload FROM desk_report WHERE kind=?", (ANSWER + key,)).fetchone()
    if row:
        payload = json.loads(row["payload"])
        check(row["id"] == digest([ANSWER + key, payload]), "Lesson receipt changed", 409)
        return payload


def _project(key, case):
    observed = case["bars"][:30]
    f = research_lab.features(observed, 30)
    missing = [] if f["volume_ratio"] is not None else ["volume"]
    return dict(id=key, cutoff=30*60000, bars=observed, missing=missing,
                context=f"{case['venue']} · Close {f['close']} paise. Relative volume {f['volume_ratio']}. "
                        "Use the first 15-minute range and at least 1.2× volume. "
                        "Allow one share, 10 paise costs and at most 100 paise risk. "
                        "Abstain with zero costs and risk if unsupported.")


@router.post("")
def start(venue: Venue, source: Literal["saved", "long", "short", "thin", "loss", "blind"]="blind"):
    if source == "blind":
        source = secrets.choice(["long", "short", "thin", "loss"])
    original, revision = _exercise(venue, source)
    bars = [[i*60000, *b[1:]] for i, b in enumerate(original)]
    case = dict(nonce=secrets.token_hex(16), venue=venue, bars=bars, revision=revision,
                source=source, version=1, start=original[0][0])
    key = digest(case)
    with db.transaction() as conn:
        conn.execute("INSERT INTO desk_policy VALUES(?,?)", (PREFIX + key, canonical(case)))
    return _project(key, case)


@router.get("/{key}")
def resume(key: Digest, venue: Venue | None = None):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        case = _load(conn, key)
        check(not venue or case["venue"] == venue, "Lesson belongs to a different venue", 404)
        return dict(prompt=_project(key, case), reveal=_prior(conn, key))


@router.post("/{key}")
def submit(key: Digest, reply: Answer):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        case = _load(conn, key)
        existing = _prior(conn, key)
        if existing:
            check(existing["answer"] == reply.model_dump(), "Response already recorded", 409)
            return existing
        bars = case["bars"]
        f = research_lab.features(bars[:30], 30)
        supported = f["side"] and (f["volume_ratio"] or 0) >= 1.2 and f["capacity"] >= 1
        required = f["side"] if supported else "ABSTAIN"
        flat = reply.side == "ABSTAIN"
        checks = {
            "direction": reply.side == required,
            "trigger": reply.trigger == ("range break" if supported else "insufficient evidence"),
            "invalidation": reply.invalidation == ("range re-entry" if supported else "wait for confirmation"),
            "risk": reply.risk == 0 if flat else 0 < reply.risk <= 100,
            "costs": reply.cost == (0 if flat else 10),
            "abstention": flat == (not supported),
        }
        feedback = [f"Review {name}. " for name, ok in checks.items() if not ok]
        if not checks["direction"]:
            feedback.append("The supported decision was " + required + ".")
        if not feedback:
            feedback.append("All six process checks passed.")
        if not supported:
            feedback.append("The range, volume or capacity check failed.")
        move = bars[-1][4] - bars[30][4]
        net = None if flat or min(bars[-1][5], bars[30][5]) < 1 else (move if reply.side=="BUY" else -move) - 10
        result = dict(answer=reply.model_dump(), bars=bars, net=net, checks=checks, lesson=key,
                      revision=case["revision"], start=case["start"], cutoff=case["start"]+30*60000,
                      score=round(100*sum(checks.values())/len(checks)), feedback=feedback,
                      next="Review a short breakout." if all(checks.values()) else "Review the weak-volume drill.",
                      order_authority=False)
        kind = ANSWER + key
        conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)",
                     (digest([kind, result]), kind, providers.now(), canonical(result)))
        return result
