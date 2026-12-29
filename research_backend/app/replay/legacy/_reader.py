"""Offline comparison checkpoints. The caller authenticates the original bytes."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from ..coverage import LEGACY_NAMES
from ..coverage._bundle import ARMS, _roles
from ..receipts._checks import check, clock, document, identifier, integer


def digest(value: object) -> str:
    data = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return sha256(data.encode()).hexdigest()


@dataclass(frozen=True)
class Identity:
    family: str
    run: str = field(repr=False)
    session: str
    legacy_id: str


@dataclass(frozen=True)
class Book:
    identity: Identity
    origin_name: str
    display_name: str
    cash_cents: int
    net_cents: int
    attempts: int
    fills: int
    closed: int
    pending: int
    opened: int
    unsettled: int
    ledger_digest: str
    history_digest: str


@dataclass(frozen=True)
class Archive:
    version: int
    status: str
    books: tuple[Book, ...]
    source_digest: str
    review_digest: str
    original: bytes = field(repr=False)

    @property
    def drained(self) -> bool:
        return self.status == "STOPPED" and not any(b.pending or b.opened or b.unsettled for b in self.books)


def _book(session: dict, identity: Identity, display: str) -> Book:
    arm = identity.legacy_id
    book = session["books"][arm]
    state = book["state"]
    account = dict(session["config"]["account"], portfolio="fx_comparison_" + arm)
    check(state["mode"] == "PAPER" and account["currency"] == "USD"
          and digest(state["account"]) == digest(account), "wrong comparison account")
    check(isinstance(book["events"], list) and isinstance(book["actions"], list)
          and isinstance(state["unsettled"], list), "invalid book history")
    previous = session["started_ms"]
    reserved: dict[str, dict] = {}
    pending: set[str] = set()
    opened: dict[str, dict] = {}
    fills: set[str] = set()
    closed = entered = delta = net = 0
    for row in book["actions"]:
        previous_at = clock(row["at"])
        check(previous <= previous_at <= session["updated_ms"], "invalid receipt clock")
        previous = previous_at
        action, data, result = row["action"], row["data"], row["result"]
        status = result["status"]
        check(action in ("RESERVE", "CANCEL", "EXPIRE", "UNPRICE", "FILL"), "unknown paper action")
        if action == "FILL":
            fid = identifier(data["fill_id"])
            check(fid not in fills, "duplicate fill")
            fills.add(fid)
        if status == "REJECTED":
            continue
        key = identifier(result["reservation"])
        if action == "RESERVE":
            check(status == "RESERVED" and key not in reserved, "duplicate or invalid order")
            reserved[key] = data
            pending.add(key)
            continue
        check(data["reservation"] == key, "reservation mismatch")
        if action in ("EXPIRE", "CANCEL"):
            check(status == ("EXPIRED" if action == "EXPIRE" else "CANCELLED"), "invalid release")
            pending.remove(key)
        elif action == "UNPRICE":
            check(status == "UNPRICED" and key in opened, "missing open position")
        else:
            amount = integer(result["cash_delta"])
            check(amount == integer(result["native_delta"]), "unexpected currency conversion")
            delta += amount
            if data["action"] == "ENTRY":
                check(status == "OPEN" and amount == -integer(data["fee"]) == integer(result["episode_net"]),
                      "invalid entry")
                pending.remove(key)
                opened[key] = data
                entered += 1
            else:
                check(data["action"] == "EXIT" and status == "CLOSED", "unsupported exit")
                entry = opened.pop(key)
                episode = state["episodes"][closed]
                order = reserved[key]
                qty = integer(entry["quantity"])
                check(integer(data["quantity"]) == qty == integer(order["quantity"]) and qty > 0 and qty % 1000 == 0
                      and order["side"] in ("BUY", "SELL"), "invalid comparison quantity")
                sign = 1 if order["side"] == "BUY" else -1
                gross = sign * (integer(data["price"]) - integer(entry["price"])) * (qty // 1000)
                check(amount == gross - integer(data["fee"]), "invalid native posting")
                total = amount - integer(entry["fee"])
                check(episode["reservation"] == key and episode["final_fill"] == fid
                      and episode["native_currency"] == "USD"
                      and integer(episode["native_net"]) == integer(result["episode_net"]) == total,
                      "episode mismatch")
                closed += 1
                net += total
    check(pending == state["pending"].keys() and opened.keys() == state["positions"].keys()
          and closed == len(state["episodes"]), "inventory mismatch")
    check(integer(state["cash"]) - integer(account["capital"]) == integer(state["native_net"]["USD"]) == delta,
          "paper cash mismatch")
    slots = [s["reservation"] for s in book["slots"].values() if s["reservation"] is not None]
    check(len(slots) == len(set(slots)) and set(slots) == pending | opened.keys(), "reservation slots mismatch")
    if session["status"] == "STOPPED":
        check(not (pending or opened or state["unsettled"]) and net == delta
              and integer(state["risk_held"]) == integer(state["capital_held"]) == 0, "undrained inventory")
    return Book(identity, LEGACY_NAMES[ord(arm)-65], display, state["cash"], net, len(reserved), entered, closed,
                len(pending), len(opened), len(state["unsettled"]), digest(state), digest(book))


def read(family: str, data: bytes, names: bytes | None = None) -> Archive:
    """Preserve native bytes, all histories and keys. A display registry never determines identity."""
    try:
        session = document(data)
        version = integer(session["version"])
        check((family, version) in (("Original", 2), ("V3", 3)), "unsupported comparison family")
        check(list(session["books"]) == list(ARMS[family]) and session["diagnostic_only"] is True
              and session["order_authority"] is False, "invalid comparison scope")
        check(session["status"] in ("STOPPED", "DRAINING", "MONITORING", "PAUSED", "STARTING", "WAITING_FOR_QUOTES"),
              "unknown comparison state")
        started = clock(session["started_ms"])
        check(started <= clock(session["updated_ms"]), "session reversed")
        day = (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=started)).date().isoformat()
        run = identifier(session["run"])
        labels = {(r["source_family"], r["legacy_id"]): r["display_name"]
                  for r in _roles(names)} if names is not None else {}
        books = tuple(_book(session, Identity(family, run, day, arm),
                            labels.get((family, arm), LEGACY_NAMES[ord(arm)-65])) for arm in ARMS[family])
        return Archive(version, session["status"], books, sha256(data).hexdigest(), digest(session["reviews"]), data)
    except (LookupError, TypeError, AttributeError, ValueError, OverflowError, RecursionError):
        raise ValueError("invalid legacy comparison checkpoint") from None
