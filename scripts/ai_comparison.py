"""One UTC session of six local FX paper books, or twelve with --overnight."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from copy import deepcopy
from datetime import UTC, date, datetime
import json
import sqlite3
import time
from uuid import uuid4

from fastapi import HTTPException

from research_backend.app import (agent_live_ai, db, paper_cycle as cycle, paper_desk as desk,
                                  paper_goals, paper_ledger as ledger, paper_orders, paper_runtime)
from research_backend.app.markets import providers, stream_plan
from research_backend.app.markets.contracts import digest
from research_backend.app.paper_budget import Blocked, require
from scripts.ai_history import LOCAL, ROOT, save as publish_json
from scripts import overnight_supervisor as supervision


def save(path, data):
    if path.name == "book.json":
        supervision.durable_save(path, data)
    else:
        publish_json(path, data)

BASE = ROOT / "fx-comparison"
ARMS = {"A": (), "B": ("ml",), "C": ("ml", "gemma"), "D": ("ml", "gemma", "bonsai"),
        "E": ("gemma",), "F": ("bonsai",)}
VERSION = 2
OVERNIGHT = ROOT / "fx-overnight"
EXPERIMENTS = {name: (name,) for name in "GHIJKL"}
ALL_ARMS = {**ARMS, **EXPERIMENTS}
IDLE = {"WAIT_OVERLAP", "WAIT_QUOTE", "LATE_RECEIPT", "STALE", "MARKET_UNAVAILABLE",
        "NO_TICKS", "TRANSPORT_UNAVAILABLE", "SESSION_WARMUP", "WAITING_FOR_SOURCE"}


def current_reviews(session):
    since = session.get("review_start_ms", session["started_ms"])
    return {k:r for k,r in session["reviews"].items() if r["at"] >= since}


def is_decision(event):
    # A recorder warming up between bars is not a rejected trading opportunity.
    return event["status"] != "NO_SIGNAL" and (event.get("had_setup") or
           event["status"] != "BLOCKED" or event["reason"] not in IDLE)


def new_book(config, slots, arm, at):
    account = config.account.model_dump()
    account["portfolio"] = "fx_comparison_" + arm
    return dict(state=ledger._initial(account, at), counters={}, decisions={}, slots=deepcopy(slots),
                actions=[], events=[], results={}, worst_drawdown=0, peak=0)


def waiting(arm, record, at, observed):
    """All required reviewers must approve before an executable retest."""
    if at >= record["facts"]["close_ms"] + 60000:
        raise Blocked("REVIEW_EXPIRED")
    for name in ALL_ARMS[arm]:
        result = record.get(name)
        if result is None or result["finished_ms"] > at:
            return True
        require(result["verdict"] == "PASS", name.upper()+"_"+result["reason"])
        if observed < result["finished_ms"] or (arm in EXPERIMENTS and observed == result["finished_ms"]):
            return True
    return False


class Book:
    """Use the native risk and ledger transitions without writing to the desktop account."""
    diagnostic_only = True
    owners = None
    paused = False
    admission = None

    def __init__(self, conn, at, arm, book, records, config):
        self.conn, self.at, self.arm, self.data, self.records = conn, at, arm, book, records
        self.goals = config.goals
        self.reviewed = {}
        self.command = digest([arm, at, len(book["actions"])])
        self.state, self.counters, self.decisions = (book[k] for k in ("state", "counters", "decisions"))

    def review(self, gap, view):
        q, item = view["quote"], view["item"]
        key = digest([item["identity"], gap["close_ms"], gap["bars"], gap["side"]])
        if key not in self.records:
            # Paired research only admits a setup observed by the running control.
            if (getattr(self, "research", None) or {}).get("candidate"):
                return True
            if q.observed_ms < gap["close_ms"]:
                return True
            facts = dict(symbol=item["symbol"], side=gap["side"], close_ms=gap["close_ms"],
                         low=gap["low"], high=gap["high"], bid=q.bid, ask=q.ask, spread=q.ask-q.bid,
                         quote_ms=q.observed_ms, bars=[b["bid"] for b in view["assessment"]["bars"]],
                         stop_points=100, target_points=300)
            self.records[key] = dict(facts=facts, at=self.at, seq=view["pin"]["quote_seq"])
        if hasattr(self, "research"):
            from scripts.overnight_runtime import evaluate
            self.setup_id = key
            self.records[key].setdefault("formation", view["assessment"]["bars"])
            evaluate(self, self.records[key])
        row = self.records[key]
        if (getattr(self, "research", None) or {}).get("candidate"):
            from scripts.overnight_trained import inputs
            row = inputs(self.arm, row, self.research)
        self.reviewed[item["symbol"]] = row
        return waiting(self.arm, row, self.at, q.observed_ms)

    def post(self, action, request):
        data = request if isinstance(request, dict) else request.model_dump()
        evidence = dict(risk_session=paper_goals.session_id(dict(venue="FX"), self.at))
        if action == "RESERVE" or (action == "FILL" and request.action == "ENTRY"):
            if self.admission:
                require(self.admission(), "ADMISSIONS_BLOCKED")
            try:
                evidence.update(ledger._authority(self.conn, self.state, request, self.at))
                evidence["reservation"] = digest([self.command, len(self.data["actions"])])
            except Blocked as error:
                evidence["blocked"] = str(error)
            except HTTPException:
                evidence["blocked"] = "UNVERIFIED_REGISTRY"
            # The registry read can outlive the supervisor's grant.
            if self.admission:
                require(self.admission(), "ADMISSIONS_BLOCKED")
        self.state, result = ledger._effect(self.state, action, data, self.at, evidence)
        self.data["state"] = self.state
        receipt = dict(at=self.at, action=action, data=data, result=result)
        if hasattr(self, "research"):
            receipt["evidence"] = evidence
            if action == "RESERVE":
                receipt["setup_id"] = self.setup_id
        self.data["actions"].append(receipt)
        return result

    def step(self, config, views, errors, flatten):
        slots = self.data["slots"]
        previous = {k:s.get("retest") or s.get("entry_gap") for k,s in slots.items()}
        pending = {k:self.state["pending"][s["reservation"]]["submitted_ms"] for k,s in slots.items()
                   if s["reservation"] in self.state["pending"]}
        for k, view in views.items():
            slots[k]["pin"] = view["pin"]
        results = cycle._advance_views(self, config, slots, None, flatten, views, errors)
        for key, row in results.items():
            view = views.get(key)
            symbol = slots[key]["definition"]["symbol"]
            gap = previous[key]
            close = view["assessment"]["primary"]["last_close_ms"] if view else None
            prior = self.data["results"].get(key, {})
            gap_close = gap["close_ms"] if gap else None
            row_close = row.get("close_ms")
            same_gap_reserved = (
                gap is not None
                and row["status"] == "RESERVED"
                and (row_close == gap_close if row_close is not None else (close is None or close == gap_close))
            )
            if (gap and prior.get("status") in ("WAIT_RETEST", "WAIT_REVIEW")
                    and not same_gap_reserved
                    and ((close and close > gap["close_ms"]) or self.at >= gap["close_ms"]+60000)):
                review = prior["status"] == "WAIT_REVIEW"
                self.data["events"].append(dict(at=self.at, symbol=symbol, status="EXPIRED",
                    reason="REVIEW_WINDOW_ENDED" if review else "NO_RETEST", close_ms=gap["close_ms"],
                    detail=f"{gap['side']} zone {gap['low']}–{gap['high']} points. " +
                    ("No fresh retest after all required approvals before the next bar." if review else
                     "No eligible return to the gap before the next bar.")))
                gap = None
            signal_close = row_close
            if signal_close is None and gap is not None and (close is None or close == gap["close_ms"]):
                signal_close = gap["close_ms"]
            if signal_close is None:
                signal_close = close
            if row["status"] == "RESERVED" and row.get("reservation") and signal_close is not None:
                for action in reversed(self.data["actions"]):
                    if (action["action"] == "RESERVE"
                            and action["result"].get("reservation") == row["reservation"]):
                        action["close_ms"] = signal_close
                        break
            if row["status"] in ("WAIT_BAR", "HOLD", "WAIT_QUOTE"):
                continue
            if prior == row and (row["status"].startswith("WAIT_") or (not gap and symbol not in self.reviewed)):
                continue
            event = dict(at=self.at, symbol=symbol,
                         status=row["status"], reason=row.get("reason") or row.get("trigger"))
            if gap:
                event["had_setup"] = True
            if not is_decision(event):
                continue
            if event["reason"] and row["status"] in ("BLOCKED","CANCELLED","CANCELED","EXPIRED","REJECTED"):
                record = self.reviewed.get(symbol, {})
                vote = next((record[k] for k in ALL_ARMS[self.arm] if k in record and
                             event["reason"] == k.upper()+"_"+record[k]["reason"]), None)
                event["close_ms"] = gap["close_ms"] if gap else close
                if vote:
                    event["detail"] = vote.get("detail", "Reviewer vetoed this setup.")
                elif view and view.get("quote") is not None:
                    q = view["quote"]
                    if key in pending and row["status"] == "REJECTED":
                        q = cycle._entry_view(view,pending[key]+config.latency_ms)["quote"]
                    zone = ""
                    if not gap and event["reason"].startswith("FVG_"):
                        bars = view["assessment"]["bars"]
                        side = "BUY" if bars[-1]["bid"]["low"] > bars[0]["bid"]["high"] else "SELL"
                        gap = cycle._gap_setup(view["assessment"],side)
                    if gap:
                        zone = f"{gap['side']} zone {gap['low']}–{gap['high']} ({gap['high']-gap['low']} points). "
                    why = {"RISK_INCREASE":"Fill risk exceeds the reservation. ",
                           "FVG_INVALIDATED":"Bid crossed the far edge of the gap. ",
                           "FVG_BELOW_SPREAD":"Gap smaller than the spread. ",
                           "ATTEMPT_LIMIT":"Pair attempt budget exhausted. ",
                           "WIN_TARGET_REACHED":"Pair win target already reached. "}
                    event["detail"] = (why.get(event["reason"],"")+zone +
                                       f"Bid {q.bid}, ask {q.ask}, spread {q.ask-q.bid} points. "
                                       f"Pair attempts {slots[key]['attempted']}.")
                else:
                    event["detail"] = "No verified quote snapshot available for this pair."
            self.data["events"].append(event)
        self.data["results"] = results
        net = sum(e["native_net"] for e in self.state["episodes"])
        self.data["peak"] = max(self.data["peak"], net)
        self.data["worst_drawdown"] = max(self.data["worst_drawdown"], self.data["peak"]-net)


def _control_gap(session, controls, config):
    # The desk receipts form a hash chain. The final RUNNING state alone
    # cannot prove there was no emergency between two polls at the same time.
    previous = session.get("control_revision")
    if (not previous or controls["plan"] != config.revision
            or controls["profile"] != stream_plan._profile()
            or set(controls["pools"].get(desk.FX, ())) != {lane.identity for lane in config.lanes}):
        return True
    if controls["revision"] == previous:
        return False
    # PAUSED -> PAUSED is a rebind, even if the symbols did not change.
    return (controls.get("previous") != previous or
            session.get("control_state") == controls["state"] == "PAUSED")


def tick(session, config, stop=False, *, protect_only=False, admission=None):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        controls = desk.settings(conn)
        at = providers.now()
        require(at >= session["updated_ms"], "CLOCK_REVERSED")
        books = [Book(conn, at, arm, book, session["reviews"], config)
                 for arm, book in session["books"].items()]
        views, errors = {}, {}
        same_profile = controls["profile"] == stream_plan._profile()
        for lane in config.lanes:
            key = lane.identity
            if not same_profile:
                errors[key] = "PROFILE_CHANGED"
                continue
            # All readers share a cursor. Ask for inactivity continuity proof
            # if even one of the simulations holds this instrument.
            owner = next((b for b in books if b.data["slots"][key]["reservation"]
                          in b.state["positions"]), books[0])
            slot = owner.data["slots"][key]
            try:
                views[key] = cycle._snapshot(owner, config, slot, key)
            except Blocked as error:
                errors[key] = str(error)
        paused = protect_only or controls["state"] != "RUNNING" or controls["plan"] != config.revision
        incompatible = {"PROFILE_CHANGED", "PLAN_CHANGED", "REGISTRY_CHANGED", "MAPPING_CHANGED"}
        flatten = (stop or session["status"] == "DRAINING" or controls["state"] == "EMERGENCY"
                   or _control_gap(session, controls, config) or incompatible.intersection(errors.values())
                   or at >= session["end_ms"] - config.close_before_ms)
        for book in books:
            if session["version"] == 3:
                book.research = session.get("research")
            book.paused = paused
            book.admission = admission
            book.step(config, views, errors, flatten)
        ready = [v for v in views.values() if v["assessment"]["ready"]
                 and not v.get("break") and not v.get("entry_block")]
        for v in ready:
            session["closes"][v["item"]["symbol"]] = v["assessment"]["primary"]["last_close_ms"]
        session.update(control_revision=controls["revision"], control_state=controls["state"],
                       updated_ms=at, ready=len(ready), status="PAUSED" if paused else
                       "MONITORING" if len(ready) == len(config.lanes) else "WAITING_FOR_QUOTES")
        if flatten:
            session["status"] = "STOPPED" if all(desk.flat(b.state) for b in books) else "DRAINING"
        session.pop("reconciliation", None)
        if session["status"] == "DRAINING":
            blocked = {}
            for book in books:
                for pos in book.state["positions"].values():
                    item = pos["item"]
                    reason = errors.get(item["identity"])
                    if pos["unpriced"] and reason and (reason in incompatible or reason == "REGISTRY_REQUIRED"
                            or at // 86_400_000 > session["end_ms"] // 86_400_000):
                        blocked[item["symbol"]] = reason
            if blocked:
                session["reconciliation"] = dict(status="RECONCILIATION_REQUIRED", blocked=blocked)
    # Keep the exact observation used by this tick out of the replay checkpoint.
    return views


def report(session, *, views=None):
    rows = []
    for arm, book in session["books"].items():
        state = book["state"]
        episodes = state["episodes"]
        fills = [a for a in book["actions"] if a["result"]["status"] == "OPEN"]
        orders = [a for a in book["actions"] if a["action"] == "RESERVE"
                  and a["result"]["status"] == "RESERVED"]
        events = book["events"]
        rows.append(dict(arm=arm, attempts=len(orders), fills=len(fills),
                         pending=len(state["pending"]), open=len(state["positions"]),
                         closed=len(episodes), wins=sum(e["native_net"] > 0 for e in episodes),
                         net_cents=sum(e["native_net"] for e in episodes),
                         drawdown_cents=book["worst_drawdown"],
                         latest=next((e for e in reversed(events) if is_decision(e)), None)))
    if session["version"] == 3 and views is not None:
        from scripts.overnight_pnl import marked_row
        for row in rows:
            arm = row["arm"]
            mark = marked_row(arm, session["books"][arm], views, session["updated_ms"])
            row.update(floating_cents=mark["floating_cents"], mark_ms=mark["mark_ms"])
    results = list(current_reviews(session).values())
    reviewers = {}
    rejections = []
    for name in (("ml", "gemma", "bonsai", "quant") if session["version"] == 3 else ARMS["D"]):
        reviews = [r[name] for r in results if name in r]
        for r in results:
            vote = r.get(name)
            if vote and vote["verdict"] == "SKIP":
                rejections.append(dict(source=name, at=vote["finished_ms"], symbol=r["facts"]["symbol"],
                    close_ms=r["facts"]["close_ms"], status="SKIP", reason=vote["reason"],
                    detail=vote.get("detail","No approval.")))
        reviewers[name] = dict(count=len(reviews), approvals=sum(v["verdict"]=="PASS" for v in reviews),
                               errors=sum("error" in v for v in reviews),
                               latency_ms=round(sum(v["latency_ms"] for v in reviews)/len(reviews)) if reviews else None)
    # Cold starts are expected abstentions. Leave archived votes intact for replay.
    if (session["version"] == 3 and not session.get("research_invalid")
            and session["research"]["model"]["status"] == "INSUFFICIENT_HISTORY"):
        waiting = sum(v.get("error") == "UNAVAILABLE" and v.get("reason") == "UNAVAILABLE"
                      and v.get("verdict") == "SKIP" for r in results if (v := r.get("quant")))
        reviewers["quant"]["waiting_history"] = waiting
        reviewers["quant"]["errors"] -= waiting
    keys = ("status", "updated_ms", "started_ms", "end_ms", "ready", "closes", "run",
            "order_authority", "diagnostic_only", "version")
    for arm,book in session["books"].items():
        for event in book["events"]:
            if ("detail" in event and is_decision(event)
                    and not (event.get("reason") or "").startswith(("ML_", "GEMMA_", "BONSAI_"))):
                rejections.append(dict(event,source=arm))
    return dict({k: session[k] for k in keys}, rows=rows, setups=len(results), reviewers=reviewers,
                reconciliation=session.get("reconciliation"),
                review_start_ms=session.get("review_start_ms",session["started_ms"]),
                rejections=sorted(rejections,key=lambda e:e["at"],reverse=True)[:24],
                latest=results[-1] if results else None)


def outcomes(session):
    """Compare closed A trades to actual fills of the same pair on the same signal bar."""
    def signal_close_ms(row):
        for value in (row.get("close_ms"), row["data"].get("close_ms"), row["result"].get("close_ms")):
            if value is not None:
                return value
        return row["at"] // 60000 * 60000

    def signals(book):
        orders = {}
        for row in book["actions"]:
            if row.get("action", "RESERVE") == "RESERVE" and row["result"]["status"] == "RESERVED":
                orders[row["result"]["reservation"]] = (
                    row["data"]["quote"]["identity"],
                    signal_close_ms(row),
                    row["data"].get("side"),
                    row.get("strategy") or row["data"].get("strategy"))
        return orders

    baseline = session["books"]["A"]
    base_orders = signals(baseline)
    seen_episodes = set()
    closed_by_key = defaultdict(list)
    for e in baseline["state"]["episodes"]:
        res = e["reservation"]
        if res in seen_episodes:
            continue
        seen_episodes.add(res)
        closed_by_key[base_orders[res]].append(e["native_net"])
    result = report(session)
    for row in result["rows"]:
        book = session["books"][row["arm"]]
        orders = signals(book)
        # Count each unique reservation once (partial fills or duplicate OPEN rows).
        # A pending reservation has not resolved yet. Do not count it as a skip.
        matched_ids = {a["data"]["reservation"] for a in book["actions"]
                       if a["result"]["status"] == "OPEN"}
        matched_ids |= set(book["state"]["pending"])
        matched_counts = Counter(orders[k] for k in matched_ids)
        skipped = []
        first_ms = book.get("first_signal_ms", 0)
        for k, nets in closed_by_key.items():
            if k[1] < first_ms:
                continue
            consume = matched_counts.get(k, 0)
            # Identical (identity, close_ms, side, strategy) collisions consume in episode order.
            skipped.extend(nets[consume:])
        row.update(missed_winners=sum(n>0 for n in skipped), avoided_losses=sum(n<0 for n in skipped),
                   skipped_baseline_net_cents=sum(skipped))
    return result


def _exposed(session):
    return any(not desk.flat(b["state"]) for b in session["books"].values())


def _checkpoint(path):
    session = json.loads(path.read_bytes())
    expected = {1: list("ABCD"), VERSION: list(ARMS), 3: list(ALL_ARMS)}.get(session["version"])
    require(list(session["books"]) == expected and session["diagnostic_only"] is True
            and session["order_authority"] is False, "INVALID_COMPARISON_CHECKPOINT")
    return session


def _session_folder(today):
    # An interrupted drain owns the worker across UTC midnight. Never start
    # a fresh set of ledgers on top of an older unresolved reservation.
    for path in sorted(today.parent.glob("????-??-??/book.json")):
        date.fromisoformat(path.parent.name)
        if _exposed(_checkpoint(path)):
            return path.parent
    return today


def start(at, run, path, *, overnight=False):
    session = _checkpoint(path) if path.exists() else None
    if session:
        require((session["version"] == 3) == overnight, "WRONG_COMPARISON_PROFILE")
        if overnight:
            from scripts.overnight_runtime import reconcile
            try:
                reconcile(session)
            except (KeyError, ValueError, TypeError, IndexError, AttributeError):
                if not _exposed(session):
                    raise
                # A damaged model or vote must not disable protective exits.
                # Reject actual ledger or slot damage even on this recovery path.
                reconcile(session, protection=True)
                session.update(status="DRAINING", research_invalid=True)
    exposed = session and _exposed(session)
    with db.transaction() as conn:
        conn.execute("BEGIN")
        controls = desk.settings(conn)
        running = (controls["state"] == "RUNNING" and controls["profile"] == stream_plan._profile()
                   and desk.FX in controls["pools"])
        if exposed:
            pinned = paper_orders.Session.model_validate(session["config"])
            require(pinned.account.portfolio == desk.FX and pinned.goals and
                    all(set(b["slots"]) == {lane.identity for lane in pinned.lanes}
                        for b in session["books"].values()), "INVALID_COMPARISON_CHECKPOINT")
            if (session["status"] == "DRAINING" or (path.parent/"stop").exists()
                    or (overnight and (path.parent.parent/"stop").exists())
                    or at >= session["end_ms"] - pinned.close_before_ms
                    or controls["state"] == "EMERGENCY" or _control_gap(session, controls, pinned)
                    or (run is not None and session["run"] != run)):
                session["status"] = "DRAINING"
                return session, pinned
            if not running or run is None:
                session["status"] = "PAUSED"
                return session, pinned
        require(running and run is not None, "PAPER_DESK_NOT_RUNNING")
        original, config = paper_runtime._book(conn, desk.FX, controls)
        if exposed and pinned != config:
            session["status"] = "DRAINING"
            return session, pinned
        definitions = {k: s["definition"] for k, s in original.previous["slots"].items()}
        require({d["symbol"] for d in definitions.values()} == set(LOCAL), "FOUR_FX_PAIRS_REQUIRED")
        slots = {k: dict(definition=d, pin=None, reservation=None, attempted=0,
                         last_close=None, exit=None, depth={}) for k, d in definitions.items()}
    if session:
        require(session["run"] == run and
                session["config"] == config.model_dump() and session["status"] != "STOPPED",
                "SESSION_CHANGED_OR_STOPPED")
        session["status"] = "STARTING"
        if not exposed and not session.get("control_revision"):
            # Legacy flat books may continue after the configuration match
            # above. A waiting retest cannot outlive unknown desk transitions.
            for book in session["books"].values():
                for slot in book["slots"].values():
                    slot.pop("retest", None)
                    slot.pop("entry_gap", None)
            session.update(control_revision=controls["revision"], control_state=controls["state"])
        if session["version"] == 1:
            session.update(version=VERSION, review_start_ms=at)
            boundary = at-at%60000
            for arm in "EF":
                book = new_book(config, slots, arm, at)
                book["first_signal_ms"] = boundary+60000
                for key,slot in book["slots"].items():
                    slot.update(last_close=boundary, pin=deepcopy(session["books"]["A"]["slots"][key]["pin"]))
                    book["decisions"][key] = boundary
                session["books"][arm] = book
    else:
        end = at - at%86400000 + (20*60+45)*60000
        require(at < end-config.cutoff_before_ms, "OUTSIDE_SESSION")
        session = dict(version=3 if overnight else VERSION, order_authority=False, diagnostic_only=True,
                       control_revision=controls["revision"], control_state=controls["state"],
                       config=config.model_dump(), run=run, started_ms=at, updated_ms=at, end_ms=end,
                       status="STARTING", reviews={}, ready=0, closes={},
                       books={arm:new_book(config, slots, arm, at) for arm in (ALL_ARMS if overnight else ARMS)})
        if overnight:
            from scripts.overnight_runtime import freeze
            session["research"] = freeze(path.parent.parent, at)
    return session, config


def _reviewers(*, overnight=False):
    import MetaTrader5 as mt
    from scripts.ai_comparison_models import Reviewers, forward, live
    run, models = forward.restore()
    if not mt.initialize(timeout=8000):
        raise RuntimeError("MT5 unavailable")
    try:
        live.check_terminal(mt)
        if overnight:
            require(mt.account_info().trade_mode == mt.ACCOUNT_TRADE_MODE_DEMO, "DEMO_REQUIRED")
        return run, Reviewers(mt, models["Forex"])
    except Exception:
        mt.shutdown()
        raise


class _Admission:
    """Only the lock-owning writer can admit from its last verified checkpoint."""

    def __init__(self, folder, lock, token):
        self.folder, self.lock = folder, lock
        self.path = folder / "book.json"
        self.gate = folder.parent / "admission.json"
        self.writer = token or uuid4().hex
        self.supervised = token is not None
        self.verified = None
        self.signature = self._signature()

    def _signature(self):
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return None
        return stat.st_ino, stat.st_mtime_ns, stat.st_size

    def commit(self, session, protecting):
        from scripts.overnight_runtime import reconcile
        session["writer"] = self.writer
        if self.supervised:
            # A failed grant write can remove the old gate. Keep the ownership
            # requirement on the session even across a standalone restart.
            session["supervisor_required"] = True
        if protecting and not session.get("research_invalid"):
            reconcile(session)
            session["protected_ms"] = session["updated_ms"]
        require(self.lock.in_transaction and self._signature() == self.signature, "CHECKPOINT_CHANGED")
        save(self.path, session)
        self.signature = self._signature()
        checkpoint = _checkpoint(self.path)
        require(digest(checkpoint) == digest(session), "CHECKPOINT_MISMATCH")
        self.verified = checkpoint

    def __call__(self):
        book = self.verified
        if not book or not self.lock.in_transaction:
            return False
        try:
            now = providers.now()
            today = datetime.fromtimestamp(now / 1000, UTC).date().isoformat()
            stamp = book["updated_ms"]
            if (self._signature() != self.signature or self.folder.name != today
                    or not 0 <= now-stamp <= supervision.STALE_MS
                    or book["started_ms"]//86_400_000 != now//86_400_000
                    or book["control_state"] != "RUNNING" or book.get("research_invalid")
                    or book.get("reconciliation") or book["status"] in {"DRAINING", "STOPPED"}
                    or (self.folder/"stop").exists() or (self.folder.parent/"stop").exists()):
                return False
            if not self.supervised:
                return book.get("supervisor_required", False) is False and not self.gate.exists()
            gate = json.loads(self.gate.read_bytes())
            return (gate["blocked"] is False and gate["writer"] == self.writer
                    and gate["day"] == today and gate["session"] == supervision.session_key(book)
                    and gate["revision"] == book["control_revision"]
                    and type(gate["checked_ms"]) is int
                    and 0 <= now - gate["checked_ms"] <= supervision.STALE_MS)
        except (OSError, KeyError, TypeError, ValueError):
            return False


def watch(folder, standby=False, *, overnight=False, writer_token=None):
    base = OVERNIGHT if overnight else BASE
    require(folder.parent == base, "WRONG_COMPARISON_ROOT")
    workers = None
    try:
        if standby:
            print("Waiting for comparison writer lock", flush=True)
        with closing(sqlite3.connect(base/"worker.sqlite3", timeout=300 if standby else 0)) as lock:
            lock.execute("BEGIN IMMEDIATE")
            at = providers.now()
            today = folder.parent / str(datetime.fromtimestamp(at / 1000, UTC).date())
            folder = _session_folder(today)
            path = folder/"book.json"
            admission = _Admission(folder, lock, writer_token) if overnight else None
            def resume(stamp, run):
                return start(stamp, run, path, overnight=overnight)
            prior = _checkpoint(path) if path.exists() else None
            if admission and not admission.supervised and (admission.gate.exists()
                    or (prior and prior.get("supervisor_required", False) is not False)):
                print("SUPERVISOR_REQUIRED. Protection only.", flush=True)
            if prior and _exposed(prior):
                session, config = resume(at, prior["run"])
                if session["status"] in ("DRAINING", "PAUSED"):
                    return monitor(folder, session, config, None, admission=admission)
            try:
                run, workers = _reviewers(overnight=True) if overnight else _reviewers()
            except Exception:
                if not prior or not _exposed(prior):
                    raise
                print("Reviewers unavailable, protecting outstanding comparison positions only.", flush=True)
                session, config = resume(providers.now(), None)
                return monitor(folder, session, config, None, admission=admission)
            if overnight and not (prior and _exposed(prior)):
                from scripts.overnight import inspect_desk
                state = inspect_desk(demo=True)
                require(state["ready"] and not (base/"stop").exists() and not (folder/"stop").exists(),
                        "CHECK_DEMO_REGISTRY_OR_STOP")
            session, config = resume(providers.now(), run)
            if admission and not prior:
                # Prove persistence before the first reservation. A resumed
                # writer must instead commit a protection-only tick first.
                admission.commit(session, protecting=True)
            monitor(folder, session, config, workers, admission=admission)
    finally:
        if workers:
            workers.shutdown()


def _publish_tick(base, session, views, overnight, failed):
    def attempt(name, operation):
        try:
            result = operation()
        except Exception as error:
            if name not in failed:
                print("PUBLICATION_DEGRADED", name, type(error).__name__, flush=True)
            failed.add(name)
            return None
        if name in failed:
            failed.remove(name)
            print("PUBLICATION_RECOVERED", name, flush=True)
        return result

    reviewed = dict(session, reviews={}) if session.get("research_invalid") else session
    summary = attempt("summary", lambda: report(reviewed, views=views))
    if summary is None:
        return
    attempt("status", lambda: save(base/"status.json", summary))

    def panel():
        data = agent_live_ai.project_comparison(summary, session["updated_ms"], overnight=overnight)
        if data is None:
            raise ValueError("Invalid comparison panel")
        save(base/"panel.json", data)
    attempt("panel", panel)


def monitor(folder, session, config, workers, *, admission=None):
    path = folder/"book.json"
    base = folder.parent
    overnight = session["version"] == 3
    warned = None
    failed = set()
    while True:
        pending = deepcopy(session)
        if workers and session["status"] != "DRAINING":
            workers.poll(current_reviews(pending))
        stop = (folder/"stop").exists() or (overnight and (base/"stop").exists())
        protecting = workers is None or (overnight and (not admission or not admission()))
        views = tick(pending, config, stop, protect_only=protecting, admission=admission)
        if overnight and not protecting and not admission():
            # Discard the whole speculative tick if the grant expired mid-cycle.
            # Reapply exits and cancellations from the last durable book.
            protecting = True
            pending = deepcopy(session)
            stop = stop or (folder/"stop").exists() or (base/"stop").exists()
            views = tick(pending, config, stop, protect_only=True, admission=admission)
        if workers and pending["status"] in ("MONITORING", "WAITING_FOR_QUOTES"):
            workers.poll(current_reviews(pending))
        if overnight and not pending.get("research_invalid"):
            pending["review_pin"] = digest(pending["reviews"])
        try:
            if admission:
                admission.commit(pending, protecting)
            else:
                save(path, pending)
        except Exception:
            print("CHECKPOINT_FAILED", folder.name, "Reconcile before restart", flush=True)
            raise
        session = pending
        warning = session.get("reconciliation")
        if warning and warned != warning:
            print("RECONCILIATION_REQUIRED", folder.name, warning["blocked"],
                  "Keep the recorder running. Preserve book.json and verify the original plan,"
                  " registry and quote history. Admissions remain blocked.", flush=True)
        warned = warning
        _publish_tick(base, session, views, overnight, failed)
        if overnight and session["status"] == "STOPPED" and not session.get("research_invalid"):
            from scripts.overnight_runtime import publish
            try:
                publish(folder)
            except Exception as error:
                print("PUBLICATION_DEGRADED", "morning", type(error).__name__, flush=True)
        if session["status"] == "STOPPED" or (workers is None and not _exposed(session)):
            break
        time.sleep(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--stop", action="store_true", help="Drain only the comparison books")
    action.add_argument("--report", action="store_true", help="Report the oldest unresolved session or today")
    action.add_argument("--standby", action="store_true", help="Wait for the current writer lock")
    parser.add_argument("--overnight", action="store_true", help="Use the separate twelve-book paper experiment")
    parser.add_argument("--writer-token", help=argparse.SUPPRESS)
    args = parser.parse_args()
    base = OVERNIGHT if args.overnight else BASE
    folder = base/str(datetime.now(UTC).date())
    if args.report:
        print(json.dumps(outcomes(_checkpoint(_session_folder(folder)/"book.json")), indent=2))
        return
    folder.mkdir(parents=True, exist_ok=True)
    if args.stop:
        (_session_folder(folder)/"stop").touch()
        return
    watch(folder, args.standby, overnight=args.overnight, writer_token=args.writer_token)


if __name__ == "__main__":
    main()
