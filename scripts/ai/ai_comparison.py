"""One UTC session of six independent local-only FX paper strategies."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from copy import deepcopy
from datetime import UTC, datetime
import json
import sqlite3
import time

from fastapi import HTTPException

from research_backend.app import (agent_live_ai, db, paper_cycle as cycle, paper_desk as desk,
                                  paper_goals, paper_ledger as ledger, paper_runtime)
from research_backend.app.markets import providers, stream_plan
from research_backend.app.markets.contracts import digest
from research_backend.app.paper_budget import Blocked, require
from scripts.ai_history import LOCAL, ROOT, save

BASE = ROOT / "fx-comparison"
ARMS = {"A": (), "B": ("ml",), "C": ("ml", "gemma"), "D": ("ml", "gemma", "bonsai"),
        "E": ("gemma",), "F": ("bonsai",)}
VERSION = 2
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
    for name in ARMS[arm]:
        result = record.get(name)
        if result is None or result["finished_ms"] > at:
            return True
        require(result["verdict"] == "PASS", name.upper()+"_"+result["reason"])
        if observed < result["finished_ms"]:
            return True
    return False


class Book:
    """Use the native risk and ledger transitions without writing to the desktop account."""
    diagnostic_only = True
    owners = None
    paused = False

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
            if q.observed_ms < gap["close_ms"]:
                return True
            facts = dict(symbol=item["symbol"], side=gap["side"], close_ms=gap["close_ms"],
                         low=gap["low"], high=gap["high"], bid=q.bid, ask=q.ask, spread=q.ask-q.bid,
                         quote_ms=q.observed_ms, bars=[b["bid"] for b in view["assessment"]["bars"]],
                         stop_points=100, target_points=300)
            self.records[key] = dict(facts=facts, at=self.at, seq=view["pin"]["quote_seq"])
        self.reviewed[item["symbol"]] = self.records[key]
        return waiting(self.arm, self.records[key], self.at, q.observed_ms)

    def post(self, action, request):
        data = request if isinstance(request, dict) else request.model_dump()
        evidence = dict(risk_session=paper_goals.session_id(dict(venue="FX"), self.at))
        if action == "RESERVE" or (action == "FILL" and request.action == "ENTRY"):
            try:
                evidence.update(ledger._authority(self.conn, self.state, request, self.at))
                evidence["reservation"] = digest([self.command, len(self.data["actions"])])
            except Blocked as error:
                evidence["blocked"] = str(error)
            except HTTPException:
                evidence["blocked"] = "UNVERIFIED_REGISTRY"
        self.state, result = ledger._effect(self.state, action, data, self.at, evidence)
        self.data["state"] = self.state
        self.data["actions"].append(dict(at=self.at, action=action, data=data, result=result))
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
                vote = next((record[k] for k in ARMS[self.arm] if k in record and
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


def tick(session, config, stop=False):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        controls = desk.settings(conn)
        at = providers.now()
        require(at >= session["updated_ms"], "CLOCK_REVERSED")
        books = [Book(conn, at, arm, book, session["reviews"], config)
                 for arm, book in session["books"].items()]
        views, errors = {}, {}
        for lane in config.lanes:
            key = lane.identity
            # All readers share a cursor. Ask for inactivity continuity proof
            # if even one of the simulations holds this instrument.
            owner = next((b for b in books if b.data["slots"][key]["reservation"]
                          in b.state["positions"]), books[0])
            slot = owner.data["slots"][key]
            try:
                views[key] = cycle._snapshot(owner, config, slot, key)
            except Blocked as error:
                errors[key] = str(error)
        paused = controls["state"] != "RUNNING" or controls["plan"] != config.revision
        flatten = stop or controls["state"] == "EMERGENCY" or at >= session["end_ms"]
        for book in books:
            book.paused = paused
            book.step(config, views, errors, flatten)
        ready = [v for v in views.values() if v["assessment"]["ready"]
                 and not v.get("break") and not v.get("entry_block")]
        for v in ready:
            session["closes"][v["item"]["symbol"]] = v["assessment"]["primary"]["last_close_ms"]
        session.update(updated_ms=at, ready=len(ready), status="PAUSED" if paused else
                       "MONITORING" if len(ready) == len(config.lanes) else "WAITING_FOR_QUOTES")
        if flatten:
            session["status"] = "STOPPED" if all(desk.flat(b.state) for b in books) else "DRAINING"


def report(session):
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
    results = list(current_reviews(session).values())
    reviewers = {}
    rejections = []
    for name in ARMS["D"]:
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
    keys = ("status", "updated_ms", "started_ms", "end_ms", "ready", "closes", "run",
            "order_authority", "diagnostic_only", "version")
    for arm,book in session["books"].items():
        for event in book["events"]:
            if ("detail" in event and is_decision(event)
                    and not (event.get("reason") or "").startswith(("ML_", "GEMMA_", "BONSAI_"))):
                rejections.append(dict(event,source=arm))
    return dict({k: session[k] for k in keys}, rows=rows, setups=len(results), reviewers=reviewers,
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


def start(at, run, path):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        controls = desk.settings(conn)
        require(controls["state"] == "RUNNING" and controls["profile"] == stream_plan._profile(),
                "PAPER_DESK_NOT_RUNNING")
        original, config = paper_runtime._book(conn, desk.FX, controls)
        definitions = {k: s["definition"] for k, s in original.previous["slots"].items()}
        require({d["symbol"] for d in definitions.values()} == set(LOCAL), "FOUR_FX_PAIRS_REQUIRED")
        slots = {k: dict(definition=d, pin=None, reservation=None, attempted=0,
                         last_close=None, exit=None, depth={}) for k, d in definitions.items()}
    if path.exists():
        session = json.loads(path.read_bytes())
        require(session["run"] == run and session["version"] in (1, VERSION) and
                list(session["books"]) == (list("ABCD") if session["version"] == 1 else list(ARMS)) and
                session["diagnostic_only"] is True and session["order_authority"] is False and
                session["config"] == config.model_dump() and session["status"] != "STOPPED",
                "SESSION_CHANGED_OR_STOPPED")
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
        session = dict(version=VERSION, order_authority=False, diagnostic_only=True,
                       config=config.model_dump(), run=run, started_ms=at, updated_ms=at, end_ms=end,
                       status="STARTING", reviews={}, ready=0, closes={},
                       books={arm:new_book(config, slots, arm, at) for arm in ARMS})
    return session, config


def watch(folder, standby=False):
    import MetaTrader5 as mt
    from scripts.ai_comparison_models import Reviewers, forward, live
    run, models = forward.restore()
    path = folder/"book.json"
    if standby:
        start(providers.now(), run, path)
    if not mt.initialize(timeout=8000):
        raise RuntimeError("MT5 unavailable")
    try:
        live.check_terminal(mt)
        with closing(sqlite3.connect(BASE/"worker.sqlite3", timeout=300 if standby else 0)) as lock:
            if standby:
                print("READY for handoff", flush=True)
            lock.execute("BEGIN IMMEDIATE")
            session, config = start(providers.now(), run, path)
            monitor(folder, session, config, Reviewers(mt, models["Forex"]))
    finally:
        mt.shutdown()


def monitor(folder, session, config, workers):
    path = folder/"book.json"
    try:
        while True:
            workers.poll(current_reviews(session))
            tick(session, config, (folder/"stop").exists() or
                 providers.now() >= session["end_ms"]-config.close_before_ms)
            workers.poll(current_reviews(session))
            save(path, session)
            summary = report(session)
            save(BASE/"status.json", summary)
            panel = agent_live_ai.project_comparison(summary,session["updated_ms"])
            if panel:
                try:
                    save(BASE/"panel.json",panel)
                except OSError as error:
                    print("Panel update failed:",type(error).__name__,flush=True)
            if session["status"] == "STOPPED":
                break
            time.sleep(1)
    finally:
        workers.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--stop", action="store_true", help="Drain only the comparison books")
    action.add_argument("--report", action="store_true", help="Compare today's closed baseline opportunities")
    action.add_argument("--standby", action="store_true", help="Preload and wait for the current writer lock")
    args = parser.parse_args()
    folder = BASE/str(datetime.now(UTC).date())
    if args.report:
        print(json.dumps(outcomes(json.loads((folder/"book.json").read_bytes())), indent=2))
        return
    folder.mkdir(parents=True, exist_ok=True)
    if args.stop:
        (folder/"stop").touch()
        return
    watch(folder, args.standby)


if __name__ == "__main__":
    main()
