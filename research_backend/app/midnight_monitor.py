"""Paired Midnight comparisons and deterministic paper routing. No trading account access."""
from dataclasses import dataclass
from datetime import date
from math import isfinite

from .strategy_midnight import rules_for
from .midnight_market import stamp

# A late third feed must never revise the votes or paper orders on another feed.
PEERS = {"brokers-mt5": ("exness",), "exness": ("brokers-mt5",),
         "dukascopy": ("brokers-mt5", "exness")}
POLICIES = ("control", "forward", "continuation", "regime", "confirmed")
MAX_DRAWDOWN = 3
MAX_DEFICIT = 2
MIN_PAIRED_DAYS = 5
REVIEW_DAYS = 30


def check(condition, message):
    if not condition:
        raise ValueError(message)


def order(case, cfg, latency):
    """Keep the original simulator's occupied slots, prices and quote-side outcomes."""
    events = case["execution"]
    placed = [e for e in events if e["state"] == "order"]
    if not placed:
        check(case["state"] in ("rejected", "unfilled"), "Missing order")
        return None
    event, = placed
    plan = case["plan"]
    side = case["side"]
    risk = (plan["entry"] - plan["stop"]) * (1 if side == "long" else -1)
    check(side in ("long", "short") and event["ms"] == case["decision"] * 1000 + latency
          and all(plan[k] == event[k] for k in ("entry", "stop", "target"))
          and case["gates"] and all(v == "PASS" for v in case["gates"].values())
          and 0 < risk == plan["risk"] <= cfg["maximum_risk_points"]
          and 0 <= plan["spread_risk"] <= cfg["spread_max_risk_fraction"]
          and 0 < plan["size"]["units"] and plan["size"]["units"] % cfg["unit_increment"] == 0
          and abs(plan["size"]["units"] * risk * 0.00001 - plan["size"]["risk_usd"]) < 1e-7
          and abs(abs(plan["target"] - plan["entry"]) / risk - plan["planned_R"]) < 1e-7
          and (plan["target"] - plan["entry"]) * (plan["entry"] - plan["stop"]) > 0
          and 0 < plan["size"]["risk_usd"] <= cfg["risk_fraction"] * cfg["equity_usd"]
          and cfg["minimum_R"] <= plan["planned_R"] <= cfg["target_cap_R"],
          "Invalid simulated admission")
    final = events[-1]
    closed = case["state"] == "closed"
    check(final["state"] == case["state"] and final.get("net_R") == case["net_r"]
          and (isfinite(case["net_r"]) if closed else case["net_r"] is None)
          and (not closed or abs((final["price"] - plan["entry"]) / (plan["entry"] - plan["stop"])
                                 - case["net_r"]) < 1e-7)
          and case["state"] in ("closed", "unfilled", "invalidated", "unresolved")
          and (not closed or any(e["state"] == "filled" for e in events)), "Unverified outcome")
    return dict(case=case["case"], decision=case["decision"], side=side, pattern=case["pattern"],
                state=case["state"], reason=case["reason"], net_r=case["net_r"],
                filled=any(e["state"] == "filled" for e in events),
                entry=plan["entry"], stop=plan["stop"], target=plan["target"],
                units=plan["size"]["units"], risk_usd=plan["size"]["risk_usd"])


def reconcile(source, continuation, regime, run):
    """Join on the entire Phase 5 control. Never substitute a peer's execution."""
    rules = rules_for("adaptive")
    cfg = rules["variants"]["adaptive"]
    key = source["symbol"], source["day"]
    check(regime["run"] == run and all((s["symbol"], s["day"]) == key
          and s["complete"] == source["complete"] for s in (continuation, regime)), "Session drift")
    day = date.fromisoformat(key[1])
    rows = {p: [] for p in POLICIES}
    decisions = set()
    for c, prior, env in zip(source["execution"], continuation["execution"], regime["cases"], strict=True):
        check({k: v for k, v in c.items() if k not in ("quality", "discovery")} == prior
              and all(c[k] == env[k] for k in ("decision", "side", "case", "pattern"))
              and c["decision"] not in decisions, "Control mismatch")
        check(stamp(day, 2) <= c["decision"] < stamp(day, 5) and c["decision"] % 180 == 0,
              "Signal outside decision window")
        decisions.add(c["decision"])
        ticket = order(c, cfg, rules["latency_ms"])
        ref = env["control"]
        check(ref["placed"] == bool(ticket) and all(ref[k] == c[k] for k in ("state", "reason", "net_r")),
              "Phase 8 control mismatch")
        if ticket:
            check(not c["quality"]["veto"] and not c["score"]["veto"]
                  and 0 <= c["quality"]["age_ms"] <= cfg["quote_max_age_ms"]
                  and 0 <= c["quality"]["spread"] <= cfg["spread_max_points"], "Unsafe vote")
            rows["control"].append(ticket)
        if env["regime"]["placed"]:
            # A regime veto may free a slot. Such a trade is never a confirmation vote.
            check(env["environment"]["action"] == "retain", "Regime veto")
            outcome = env["regime"]
            if ticket:
                check(outcome == ref, "Execution drift")
                rows["regime"].append(ticket)
            else:
                check(c["reason"] == "PAIR_BUSY", "Reactivated rejection")
                rows["regime"].append({**{k: c[k] for k in ("case", "side", "decision", "pattern")},
                                       **outcome})
    for name, session in (("forward", source), ("continuation", continuation)):
        for c in session[name]:
            ticket = order(c, cfg, rules["latency_ms"])
            if ticket:
                rows[name].append(ticket)
    return dict(symbol=key[0], day=key[1], complete=source["complete"], orders=rows)


def signals(session):
    retained = {t["case"] for t in session["orders"]["regime"]}
    return {(t["decision"], t["side"], t["pattern"]) for t in session["orders"]["control"]
            if t["case"] in retained}


def confirm(broker, session, peers):
    """Join contemporaneous eligible submissions only. Fills and returns cannot vote."""
    check(set(peers) == set(PEERS[broker]), "Missing confirmation feed")
    for peer in peers.values():
        check((peer["day"], peer["symbol"]) == (session["day"], session["symbol"]), "Wrong peer session")
    local = signals(session)
    votes = {name: signals(s) for name, s in peers.items()}
    accepted = []
    for t in session["orders"]["control"]:
        key = t["decision"], t["side"], t["pattern"]
        matches = [name for name, keys in votes.items() if key in keys]
        if key in local and matches:
            accepted.append(dict(t, peers=matches))
    return {**session, "orders": {**session["orders"], "confirmed": accepted}}


@dataclass
class Performance:
    orders: int = 0
    filled: int = 0
    closed: int = 0
    days: int = 0
    wins: int = 0
    stale: int = 0
    unresolved: int = 0
    net: float = 0
    peak: float = 0
    drawdown: float = 0

    def add(self, tickets):
        before = self.closed
        for t in sorted(tickets, key=lambda x: x["decision"]):
            self.orders += 1
            self.filled += t["filled"]
            self.stale += t["reason"] == "STALE_QUOTE"
            self.unresolved += t["state"] == "unresolved"
            if t["state"] == "closed":
                self.closed += 1
                self.wins += t["net_r"] > 0
                self.net += t["net_r"]
                self.peak = max(self.peak, self.net)
                self.drawdown = max(self.drawdown, self.peak - self.net)
        self.days += self.closed > before
        return self.closed > before

    def report(self):
        return dict(**vars(self), win_pct=100 * self.wins / self.closed if self.closed else None)


def evaluate(sessions):
    """Restart from empty evidence per scope, broker and pair. Rollbacks latch until a new study."""
    scores = {p: Performance() for p in (*POLICIES, "paper")}
    paired = {p: 0 for p in POLICIES[1:]}
    stops = {}
    ledger = []
    confirmations = []
    last = None
    complete = 0
    for s in sessions:
        day = s["day"]
        check(last is None or day > last, "Repeated or out-of-order session")
        last = day
        complete += s["complete"]
        # Choose before observing this day's results. Never switch on an intraday loss.
        route = "control" if "confirmed" in stops else "confirmed"
        tickets = s["orders"][route]
        confirmations.extend(dict(t, day=day) for t in s["orders"]["confirmed"])
        ledger.extend(dict(t, day=day, route=route) for t in tickets)
        scores["paper"].add(tickets)
        base = scores["control"]
        changed = base.add(s["orders"]["control"])
        for p in paired:
            score = scores[p]
            traded = score.add(s["orders"][p])
            paired[p] += traded or changed
            reason = None
            if score.unresolved or base.unresolved:
                reason = "Unresolved execution"
            elif score.drawdown >= MAX_DRAWDOWN:
                reason = "Drawdown limit"
            elif paired[p] >= MIN_PAIRED_DAYS and base.net - score.net >= MAX_DEFICIT:
                reason = "Control deficit"
            if reason:
                stops.setdefault(p, dict(day=day, reason=reason))
    eligible = []
    for p in paired:
        score, baseline = scores[p], scores["control"]
        if (p not in stops and min(score.days, baseline.days) >= REVIEW_DAYS
                and score.net > max(0, baseline.net) and score.drawdown <= baseline.drawdown
                and score.wins * baseline.closed >= baseline.wins * score.closed):
            eligible.append(p)
    return dict(sessions=len(sessions), complete=complete, last=last, stops=stops, review=eligible,
                scores={k: v.report() for k, v in scores.items()}, ledger=ledger, confirmed=confirmations,
                next_policy="control" if "confirmed" in stops else "confirmed")
