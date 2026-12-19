"""Transactional paper driver. No HTTP order input, provider client or connected balance."""
from copy import deepcopy
import json

from fastapi import HTTPException
from pydantic import TypeAdapter

from . import db, event_store, paper_baselines, paper_goals, paper_ledger as ledger, paper_orders
from .markets import instrument_registry as registry, providers, stream_plan
from .markets.contracts import canonical, digest
from .markets.stream_integrity import sequence
from .paper_budget import Blocked, Conversion, Name, require

PREFIX = "PAPER_RUN_V1/"
SUPERVISED = ("desk_fx_v1", "desk_india_v1")


def _read(conn, kind, *, command=None):
    if command is None:
        saved = conn.execute("SELECT payload FROM desk_policy WHERE key=?", (kind,)).fetchone()
        row = conn.execute(f"SELECT id,payload FROM desk_report WHERE kind=? ORDER BY {sequence(conn)} DESC LIMIT 1",
                           (kind,)).fetchone()
        if not saved and not row:
            return None
        require(saved and row, "PAPER_HEAD_MISMATCH")
    else:
        row = conn.execute("SELECT id,payload FROM desk_report WHERE kind=? AND id=?",
                           (kind, digest([kind, command]))).fetchone()
        if not row:
            return None
    body = json.loads(row[1])
    pin = body.pop("receipt")
    require(pin == digest([kind, body]) and row[0] == digest([kind, body["command"]])
            and (body["command"] == command if command is not None else saved[0] == pin),
            "PAPER_RECEIPT_MISMATCH")
    return dict(body, receipt=pin)


class Book:
    """Pin one stream cut for the entire cycle under the same lock as the holds and postings."""

    def __init__(self, conn, portfolio, command, request):
        self.conn = conn
        self.kind = ledger._record_key(portfolio)
        self.run = PREFIX + portfolio
        self.command = command
        self.request = request
        self.previous = _read(conn, self.run)
        self.state, self.head, self.revision, last, self.commands, _ = ledger._load(conn, self.kind)
        self.at = providers.now()
        require(self.head == (self.previous and self.previous["head"]), "PAPER_POOL_CHANGED")
        require(self.at >= max(last, self.previous["at"] if self.previous else 0), "CLOCK_REVERSED")
        self.actions = []
        self.counters = deepcopy(self.previous.get("counters", {})) if self.previous else {}
        self.decisions = dict(self.previous.get("decisions", {})) if self.previous else {}
        self.goals = None
        self.owners = None
        self.paused = False
        self.exit_items = {}

    def post(self, action, req):
        data = req if isinstance(req, dict) else req.model_dump()
        key = digest([self.run, self.command, len(self.actions)])
        require(key not in self.commands, "PAPER_COMMAND_MISMATCH")
        evidence = dict(cycle=self.command)
        if self.goals:
            venue = "FX" if self.state["account"]["currency"] == "USD" else "NSE"
            evidence["risk_session"] = paper_goals.session_id(dict(venue=venue), self.at)
        if action == "FILL" and req.action == "EXIT" and req.reservation in self.exit_items:
            current = self.exit_items[req.reservation]
            prior = self.state["positions"][req.reservation]["item"]
            require(current["mapping_version"] == prior["mapping_version"], "MAPPING_CHANGED")
            evidence["exit_segments"] = current["calendar"]["segments"]
            evidence["exit_registry"] = self.exit_registry
        if action == "RESERVE" or (action == "FILL" and req.action == "ENTRY"):
            try:
                evidence.update(ledger._authority(self.conn, self.state, req, self.at))
                evidence["reservation"] = digest([self.kind, key])
            except Blocked as error:
                evidence["blocked"] = str(error)
            except HTTPException:
                evidence["blocked"] = "UNVERIFIED_REGISTRY"
        self.state, receipt = ledger._append(self.conn, self.kind, key, action, data, self.at,
                                               evidence, self.state, self.head, self.revision, project=True)
        self.head, self.revision = receipt["receipt"], receipt["revision"]
        self.actions.append(dict(action=action, data=data, result=receipt))
        return receipt

    def record(self, config, slots, results):
        previous = self.previous["receipt"] if self.previous else None
        body = dict(mode="PAPER", order_authority=False, at=self.at, config=config, command=self.command,
                    request=self.request, previous=previous, actions=self.actions, head=self.head,
                    revision=self.revision, slots=slots, results=results, lesson="paper.reservations.v1")
        if config.get("goals"):
            body["counters"] = self.counters
            body["decisions"] = self.decisions
            if getattr(self,"study",None):
                body["study"] = self.study
            if getattr(self,"study_error",None):
                body["study_error"] = self.study_error
        pin = digest([self.run, body])
        self.conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)",
                          (digest([self.run, self.command]), self.run, self.at, canonical(dict(body, receipt=pin))))
        self.conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)", (self.run, pin))
        for identity, result in results.items():
            status = result["status"]
            reason = result.get("blocked") or result.get("trigger") or result.get("reason")
            # The ledger emits all economic transitions. Add only the decision context here.
            if status not in ("BLOCKED", "NO_SIGNAL", "WAIT_QUOTE", "EXIT_WAIT", "CANCELLED",
                              "EXPIRED", "CLOSED", "REDUCED", "UNPRICED"):
                continue
            prior = self.previous["results"].get(identity)
            if result == prior:
                continue
            definition = slots[identity]["definition"]
            severity = "CRITICAL" if status in ("UNPRICED", "EXIT_WAIT") else "INFO"
            event_store.emit(self.conn, key=digest([pin, identity]), stage="PAPER_" + status,
                             mode="PAPER", severity=severity, at_ms=self.at, venue=definition["venue"],
                             symbol=definition["symbol"], reason=reason, lesson=body["lesson"])
        return dict(body, receipt=pin)


def start(session: paper_orders.Session):
    """Use a new isolated pool and an explicitly selected subset of the observation slots."""
    config = session.model_dump()
    if not session.goals:
        config.pop("goals")
    session = paper_orders.Session.model_validate(config)
    portfolio = session.account.portfolio
    require(portfolio not in SUPERVISED, "SUPERVISED_ACCOUNT")
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        saved = _read(conn, PREFIX+portfolio, command="@start")
        if saved:
            require(saved["config"] == config, "CONFIG_CONFLICT")
            return saved
        book = Book(conn, portfolio, "@start", {})
        require(not book.previous, "SESSION_EXISTS")
        plan = stream_plan.read(conn)
        require(plan["revision"] == session.revision and plan["enabled"]
                and plan["profile"] == stream_plan._profile(), "PLAN_CHANGED")
        receipt = registry.read(conn, session.registry_id)
        day = receipt["day"]
        require(receipt["created_ms"] <= book.at and registry.current_id(conn, day) == receipt["id"],
                "REGISTRY_CHANGED")
        members = {m["identity"]: m["mapping_version"] for g in plan["groups"] for m in g["members"]}
        items = {item["identity"]: item for item in receipt["instruments"]}
        slots = {}
        for lane in session.lanes:
            item = items.get(lane.identity)
            require(item and members.get(lane.identity) == item["mapping_version"], "MAPPING_CHANGED")
            require(not session.goals or item["currency"] == session.account.currency, "NATIVE_GOALS_REQUIRED")
            paper_orders.validate(lane, item, day)
            slots[lane.identity] = dict(definition=paper_baselines.definition(item), pin=None, reservation=None,
                                        attempted=0, last_close=None, exit=None, depth={})
        book.post("CREATE", session.account)
        return book.record(config, slots, {})


def step(portfolio: str, command: str, *, conversion: Conversion | None = None, flatten: bool = False):
    """An explicit simulator cycle. Never accepts quotes, directions, fills or a caller clock."""
    from .paper_cycle import advance

    TypeAdapter(Name).validate_python(command, strict=True)
    require(portfolio not in SUPERVISED, "SUPERVISED_ACCOUNT")
    rate = Conversion.model_validate(conversion.model_dump()) if conversion is not None else None
    require(type(flatten) is bool, "INVALID_CONTROL")
    request = dict(conversion=rate.model_dump() if rate else None, flatten=flatten)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        ledger._record_key(portfolio)
        retry = _read(conn, PREFIX+portfolio, command=command)
        if retry:
            require(retry["request"] == request, "COMMAND_CONFLICT")
            return retry
        book = Book(conn, portfolio, command, request)
        require(book.previous, "UNKNOWN_SESSION")
        config = book.previous["config"]
        slots = deepcopy(book.previous["slots"])
        if rate and book.state["unsettled"]:
            book.post("SETTLE", rate)
        results = advance(book, paper_orders.Session.model_validate(config), slots, rate, flatten)
        return book.record(config, slots, results)


def latest(portfolio: str):
    ledger._record_key(portfolio)
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return _read(conn, PREFIX+portfolio)
