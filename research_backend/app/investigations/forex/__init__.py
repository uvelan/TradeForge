"""Read-only investigation of a frozen three-bar FX gap and its native comparison books."""

from copy import deepcopy
from typing import Literal

from pydantic import Field

from scripts import ai_comparison

from ... import paper_baselines
from ...contracts_v2 import ID, Record, Snapshot, Stamp
from ...fx_news.read import Access, PairView, Quotes, project
from ...paper_budget import Blocked
from ...research_agent import Result, digest
from ...research_agent.forex import ForexCoordinator
from ...research_tools import Cell, Projection
from ...research_tools.forex import Forex, macro


class Vote(Record):
    reviewer: ID
    verdict: Literal["PASS", "SKIP"]
    reason: ID
    finished_ms: Stamp


class Book(Record):
    family: Literal["six", "twelve"]
    arm: ID
    cutoff_ms: Stamp
    votes: tuple[Vote, ...]
    cost_minor: Stamp
    unpriced: bool
    receipt: str = Field(pattern=r"^[0-9a-f]{64}$")


class Comparison(Record):
    original: Book
    timing: Literal["waiting", "blocked", "reviewed"]


class Note(Record):
    snapshot: Snapshot
    case: ID
    portfolio: ID
    version: Stamp
    pin: ID
    gap: Literal["BUY", "SELL"]
    evidence: PairView
    books: tuple[Comparison, ...]
    result: Result
    movement: Literal["spread_only", "repricing", "disagreement", "unchanged"]
    retrospective: bool
    expires_ms: Stamp


def fingerprint(instrument, assessment, quotes: Quotes, books: tuple[Book, ...]):
    return digest([instrument, assessment, quotes.model_dump(mode="json"), [b.model_dump(mode="json") for b in books]])


def _compare(books, cut, close, observed):
    expected = {
        (family, key)
        for family, arms in (("six", ai_comparison.ARMS), ("twelve", ai_comparison.ALL_ARMS))
        for key in arms
    }
    if len(books) != 18 or {(b.family, b.arm) for b in books} != expected:
        raise ValueError("Missing or duplicate native comparison")
    results = []
    for book in books:
        votes = {v.reviewer: v.model_dump() for v in book.votes}
        if (
            book.cutoff_ms != cut
            or len(votes) != len(book.votes)
            or not votes.keys() <= set(ai_comparison.ALL_ARMS[book.arm])
            or any(not close <= v.finished_ms <= cut for v in book.votes)
        ):
            raise ValueError("Unmatched cutoff or review")
        try:
            waiting = ai_comparison.waiting(book.arm, dict(facts={"close_ms": close}, **votes), cut, observed)
            timing = "waiting" if waiting else "reviewed"
        except Blocked:
            timing = "blocked"
        results.append(Comparison(original=book, timing=timing))
    return tuple(results)


def investigate(
    coordinator: ForexCoordinator,
    journal,
    access,
    clock_ms,
    *,
    instrument,
    assessment,
    quotes: Quotes,
    books: tuple[Book, ...],
    pin: str,
    fixture,
) -> Note:
    """Compare supplied historical receipts only. The caller owns the independent tape pin."""
    if not isinstance(coordinator, ForexCoordinator):
        raise PermissionError("FX case required")
    task = coordinator.task
    snap = task.snapshot
    cut = snap.scope.cutoff_ms
    instrument, assessment = deepcopy((instrument, assessment))
    quotes = Quotes.model_validate(quotes)
    books = tuple(Book.model_validate(b) for b in books)
    requests = {r.tool: r for r in task.references}
    if (
        pin != fingerprint(instrument, assessment, quotes, books)
        or set(requests) != {"macro", "spread", "peer"}
        or any(requests[k].reference != pin for k in ("spread", "peer"))
        or instrument["venue"] != "FX"
        or instrument["symbol"] != snap.scope.subject
        or assessment["at_ms"] != cut
        or quotes.snapshot != snap
        or quotes.after.ask <= 0
    ):
        raise PermissionError("Unbound gap investigation")
    gap = paper_baselines.signal(instrument, assessment)
    if not gap:
        raise ValueError("No original FX gap")
    close = assessment["bars"][-1]["end_ms"]
    if not close <= quotes.after.at_ms <= cut < close + 60000:
        raise ValueError("Outside original quote window")
    comparisons = _compare(books, cut, close, quotes.after.at_ms)

    def permitted(s):
        grant = Access.model_validate(access(s))
        if not grant.model:
            raise PermissionError("Separate model-use grant required")
        return grant

    bound = permitted(snap)

    def live(_):
        return permitted(snap) == bound

    view = project(journal, snap, permitted, clock_ms, quotes=quotes)
    movement = view.movement
    projection = macro(requests["macro"], journal, permitted, clock_ms)

    def row(tool, fields):
        return Projection(
            request=requests[tool],
            access="model",
            dataset="historical",
            expires_ms=view.expires_ms,
            fields=tuple(
                Cell(name=name, value=value, source=pin, available_ms=cut, scope=snap.scope)
                for name, value in fields.items()
            ),
        )

    spread = row("spread", dict(bid=quotes.after.bid, ask=quotes.after.ask, age_ms=cut - quotes.after.at_ms))
    peer = row(
        "peer",
        dict(
            orientation=1 if movement.orientation == "POSITIVE" else -1,
            fresh=int(movement.peer_state == "fresh"),
            age_ms=cut - quotes.comparison.at_ms if quotes.comparison else -1,
        ),
    )
    catalogue = Forex(snap, task.references, (projection, spread, peer), live, clock_ms)
    if not live(None):
        raise PermissionError("Display grant changed")

    def guarded(model, payload):
        if fixture is None or not live(None) or clock_ms() >= view.expires_ms:
            raise PermissionError("Unavailable fixture or grant")
        return fixture(model, payload)

    result = coordinator.investigate(catalogue, guarded)
    if not result or result != coordinator.current() or not live(None):
        raise PermissionError("Expired investigation")
    deadline = min(view.expires_ms, task.deadline, result.expires)
    now = clock_ms()
    if type(now) is not int or not cut <= now < deadline:
        raise PermissionError("Expired evidence")
    bid, ask = movement.bid_change, movement.ask_change
    label = (
        "unchanged"
        if not bid and not ask
        else "spread_only"
        if not bid
        else "repricing"
        if bid * ask > 0
        else "disagreement"
    )
    return Note(
        snapshot=snap,
        case=task.case,
        portfolio=task.portfolio,
        version=task.version,
        pin=pin,
        gap=gap,
        books=comparisons,
        result=result,
        evidence=view,
        movement=label,
        retrospective=now >= close + 60000,
        expires_ms=deadline,
    )
