"""FX desk adapter for saved paper evidence. No cross-profile reads or new decisions."""

from copy import deepcopy
from typing import Literal

from ..agent_live_ai import project_comparison
from ..contracts_v2 import ID, Record, Snapshot, Stamp
from ..forex_workspace import currencies, sessions
from ..fx_news.read import Access, Quotes, project
from ..investigations.forex import Note
from ..research_agent import digest
from ..research_agent.forex import ForexCoordinator


class Exposure(Record):
    snapshot: Snapshot
    portfolio: ID
    native_currency: ID
    base_units: int
    quote_units: int
    realized_minor: int
    unrealized_minor: int | None
    swap_minor: int | None
    cost_minor: Stamp


class Control(Record):
    family: Literal["six", "twelve"]
    arm: ID
    net_cents: int
    floating_cents: int | None
    open_positions: Stamp
    unpriced: bool
    receipt: ID


class Panel(Record):
    note: Note
    exposure: Exposure
    controls: tuple[Control, ...]
    london: tuple[Stamp, Stamp]
    midnight: tuple[str, Stamp, Stamp]
    rollover: bool
    weekly: ID
    spread_points: Stamp
    peer_age_ms: Stamp | None
    retrospective: bool
    fingerprint: ID


def fingerprint(note, exposure, six, twelve):
    return digest([note.model_dump(mode="json"), exposure.model_dump(mode="json"), six, twelve])


def panel(
    coordinator: ForexCoordinator,
    note: Note,
    exposure: Exposure,
    *,
    six,
    twelve,
    pin: str,
    journal,
    access,
    clock_ms,
    quotes: Quotes,
) -> Panel:
    """Retain the native book rows separately. Never pool across families, pairs or accounts."""
    if not isinstance(coordinator, ForexCoordinator):
        raise PermissionError("FX case required")
    task = coordinator.task
    snap = task.snapshot
    cut = snap.scope.cutoff_ms
    note, exposure, quotes = Note.model_validate(note), Exposure.model_validate(exposure), Quotes.model_validate(quotes)
    six, twelve = deepcopy((six, twelve))
    if (
        note.snapshot != snap
        or exposure.snapshot != snap
        or exposure.portfolio != task.portfolio
        or (note.case, note.portfolio, note.version) != (task.case, task.portfolio, task.version)
        or exposure.native_currency != currencies(snap.scope.subject)[1]
        or fingerprint(note, exposure, six, twelve) != pin
        or coordinator.current() != note.result
    ):
        raise PermissionError("Desk scope, receipt or account mismatch")
    by_arm = {(c.original.family, c.original.arm): c.original for c in note.books}
    controls = []
    for family, raw, version in (("six", six, 2), ("twelve", twelve, 3)):
        original = project_comparison(raw, cut, overnight=version == 3)
        if (
            not original
            or raw["version"] != version
            or original["updated_ms"] != cut
            or original["review_start_ms"] > cut
        ):
            raise ValueError("Unmatched comparison book")
        for row in original["rows"]:
            key = family, row["arm"]
            book = by_arm.get(key)
            latest = row["latest"]
            if (
                not book
                or book.cutoff_ms != cut
                or latest
                and (latest["symbol"] != snap.scope.subject or latest["at"] > cut or (latest["close_ms"] or 0) > cut)
            ):
                raise ValueError("Foreign or late comparison")
            unpriced = book.unpriced or bool(row["open"] and row["floating_cents"] is None)
            controls.append(
                Control(
                    family=family,
                    arm=row["arm"],
                    net_cents=row["net_cents"],
                    floating_cents=None if unpriced else row["floating_cents"],
                    open_positions=row["open"],
                    unpriced=unpriced,
                    receipt=book.receipt,
                )
            )
    if len(controls) != len(note.books) or len(controls) != 18:
        raise ValueError("Incomplete comparison")

    def permitted(s):
        grant = Access.model_validate(access(s))
        if not grant.model:
            raise PermissionError("Model evidence withdrawn")
        return grant

    current = project(journal, snap, permitted, clock_ms, quotes=quotes)
    if current != note.evidence or coordinator.current() != note.result:
        raise PermissionError("Changed evidence")
    now = clock_ms()
    if type(now) is not int or not cut <= now < min(note.expires_ms, current.expires_ms, task.deadline):
        raise PermissionError("Expired desk view")
    return Panel(
        note=note,
        exposure=exposure,
        controls=tuple(controls),
        fingerprint=pin,
        spread_points=quotes.after.ask - quotes.after.bid,
        peer_age_ms=cut - quotes.comparison.at_ms if quotes.comparison else None,
        retrospective=note.retrospective or now >= cut - cut % 60000 + 60000,
        **sessions(cut // 1000),
    )
