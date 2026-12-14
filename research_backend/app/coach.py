"""Offline practice with atomic hypothesis, review schedule and journal publication."""

import json
from time import time_ns
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from . import db, domain
from .analysis_evidence import canonical
from .coach_lessons import COURSE
from .portfolio_risk import Contract
from .schemas import JournalInput
from .strategy_evidence import fingerprint

router = APIRouter(prefix="/api/learning/coach")
DAY = 86_400_000
INTERVALS = (600_000, DAY, 3 * DAY, 7 * DAY, 14 * DAY, 30 * DAY)


class Answer(Contract):
    request_id: str = Field(pattern=r"^[a-f0-9-]{32,36}$")
    revision: int = Field(ge=0, le=2**31 - 1)
    prompt_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    choice: Literal["A", "B"]
    reasoning: str = Field(min_length=10, max_length=1000)
    confidence: Literal["LOW", "MEDIUM", "HIGH"]
    review: str | None = Field(None, pattern=r"^R-[0-9]{5,12}$")


def now():
    return time_ns() // 1_000_000


def latest(conn, key):
    row = conn.execute(
        "SELECT receipt FROM coach_attempts WHERE skill=? ORDER BY revision DESC LIMIT 1",
        (key,),
    ).fetchone()
    return json.loads(row[0]) if row else None


def prompt(key, previous):
    skill = COURSE[key]
    revision = previous["revision"] if previous else 0
    case = skill.cases[revision % len(skill.cases)]
    choices = list(case.choices)
    if (revision // len(skill.cases)) % 2:
        choices.reverse()
    data = {
        "skill": key,
        "revision": revision,
        "title": skill.title,
        "objective": skill.objective,
        "evidence": case.evidence,
        "choices": choices,
        "version": 1,
    }
    return {**data, "prompt_id": fingerprint(data)}, case


def check_key(key):
    if key not in COURSE:
        raise HTTPException(404, "Unknown coach objective")


def advance(previous, correct, stamp):
    if previous and stamp < previous["submitted"]:
        raise HTTPException(409, "Clock moved backwards. Check the system clock.")
    if not correct:
        return 0, stamp + INTERVALS[0]
    if previous and stamp < previous["due"]:
        return previous["level"], previous["due"]
    level = min(len(INTERVALS) - 1, (previous["level"] if previous else 0) + 1)
    return level, stamp + INTERVALS[level]


def deviations(conn):
    return [
        dict(r)
        for r in conn.execute("""
        SELECT l.journal_id, l.run, l.seq, json_extract(l.payload,'$.note') AS note
        FROM forward_lessons l JOIN journal_entries j ON j.id=l.journal_id
        WHERE json_extract(l.payload,'$.verdict')='DEVIATION'
        AND NOT EXISTS(SELECT 1 FROM forward_lessons n
          WHERE n.run=l.run AND n.seq=l.seq AND n.revision>l.revision)
        ORDER BY j.sequence DESC LIMIT 20""")
    ]


def recent_results(conn, key):
    receipts = [
        json.loads(row[0]) for row in conn.execute(
            "SELECT receipt FROM coach_attempts WHERE skill=? ORDER BY revision DESC LIMIT 10",
            (key,),
        )
    ]
    misses = [row for row in receipts if not row["correct"]]
    streak = next((i for i, row in enumerate(receipts) if row["correct"]), len(receipts))
    return {
        "attempts": len(receipts),
        "misses": len(misses),
        "high_confidence_errors": sum(row["confidence"] == "HIGH" for row in misses),
        "miss_streak": streak,
        "last_miss": misses[0]["journal_id"] if misses else None,
    }


@router.get("")
def overview():
    with db.transaction() as conn:
        conn.execute("BEGIN")
        stamp = now()
        skills = []
        for key in COURSE:
            prev = latest(conn, key)
            card, _ = prompt(key, prev)
            skills.append(
                {
                    **card,
                    "level": prev["level"] if prev else 0,
                    "due": prev["due"] if prev else None,
                    "correct": prev["total_correct"] if prev else 0,
                    "ready": not prev or prev["due"] <= stamp,
                    "recent": recent_results(conn, key),
                }
            )
        priority = min(
            skills,
            key=lambda s: (
                0 if s["revision"] and s["ready"] else 1 if not s["revision"] else 2,
                -s["recent"]["miss_streak"] if s["ready"] else 0,
                -s["recent"]["high_confidence_errors"] if s["ready"] else 0,
                s["due"] or 0,
            ),
        )
        return {
            "source": "SYNTHETIC_LEARNING_ONLY",
            "skills": skills,
            "recommended": priority["skill"],
            "reviews": deviations(conn),
        }


@router.get("/{key}/history")
def history(key: str, before: int = Query(2**31, ge=1, le=2**31)):
    check_key(key)
    rows = db.rows(
        "SELECT receipt FROM coach_attempts WHERE skill=? AND revision<? ORDER BY revision DESC LIMIT 10",
        (key, before),
    )
    return [json.loads(row["receipt"]) for row in rows]


def record(conn, key, answer):
    raw = canonical(answer.model_dump())
    prior = conn.execute(
        "SELECT * FROM coach_attempts WHERE request_id=?", (answer.request_id,)
    ).fetchone()
    if prior:
        if prior["skill"] != key or raw != prior["request"]:
            raise HTTPException(409, "Attempt ID already used")
        return json.loads(prior["receipt"])
    prev = latest(conn, key)
    card, case = prompt(key, prev)
    if card["revision"] != answer.revision or card["prompt_id"] != answer.prompt_id:
        raise HTTPException(
            409, "Exercise changed. Refresh the coach before answering."
        )
    if answer.review and not any(
        r["journal_id"] == answer.review for r in deviations(conn)
    ):
        raise HTTPException(409, "Refresh to select a current forward deviation")
    stamp = now()
    expected = case.choices[case.answer]
    picked = card["choices"][0 if answer.choice == "A" else 1]
    correct = picked == expected
    level, due = advance(prev, correct, stamp)
    revision = answer.revision + 1
    text = (
        f"Synthetic practice · {key} v1 · attempt {revision}\n{case.evidence}\n"
        f"Choice · {picked} · confidence {answer.confidence}\n{answer.reasoning}\n"
        f"Review · {case.feedback}\nPrompt {answer.prompt_id}"
    )
    if answer.review:
        text += "\nForward deviation · " + answer.review
    journal = domain.insert_journal(
        conn,
        JournalInput(
            kind="R",
            title="Coach · " + card["title"],
            content=text,
            tags=["coach", "synthetic", key, "correct" if correct else "mistake"],
        ),
    )[0]
    receipt = {
        "revision": revision,
        "submitted": stamp,
        "journal_id": journal,
        "correct": correct,
        "total_correct": (prev["total_correct"] if prev else 0) + int(correct),
        "level": level,
        "due": due,
        "prompt": card,
        "picked": picked,
        "expected": expected,
        "reasoning": answer.reasoning,
        "confidence": answer.confidence,
        "review": answer.review,
        "feedback": case.feedback,
    }
    conn.execute(
        "INSERT INTO coach_attempts VALUES(?,?,?,?,?,?)",
        (key, revision, answer.request_id, raw, canonical(receipt), journal),
    )
    return receipt


@router.post("/{key}/attempts")
def submit(key: str, answer: Answer):
    check_key(key)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        receipt = record(conn, key, answer)
    try:
        domain.journal_materialize()
    except OSError as exc:
        raise HTTPException(
            503, "Attempt recorded. Retry the same answer to refresh the journal file."
        ) from exc
    return receipt
