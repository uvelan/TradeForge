"""One historical entry stream across all five timeframe pairs. No order access."""
from collections import Counter, defaultdict
from datetime import datetime
from statistics import median
from zoneinfo import ZoneInfo

from . import agent_charges, agent_exits, agent_pairs, agent_participation, agent_replay
from .agent_replay import COOLDOWN, HORIZON, INDIA_HORIZON, MINUTE
from .markets.contracts import check

LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")
PRIORITY = {name: rank for rank, (name, _, _) in enumerate(agent_pairs.PAIRS)}
TARGET_RULES = ("targeted", "adaptive", "model")


def _cash(session, i, proof, *, aligned=False):
    """Long-only entries near the session HLC3 volume-weighted mean."""
    bars = session["bars"]
    at = bars[i][0]+MINUTE
    if at+INDIA_HORIZON*MINUTE > session["end"]-15*MINUTE:
        return "late"
    if i < 19 or at-session["start"] != (i+1)*MINUTE:
        return "session_gap"
    prefix = bars[:i+1]
    volume = sum(b[5] for b in prefix)
    if not volume:
        return "volume"
    total = sum((b[2]+b[3]+b[4])*b[5] for b in prefix)
    if bars[i][4]*3*volume <= total:
        return "vwap"
    recent = prefix[-15:]
    low = min(b[3] for b in recent)
    if aligned:
        # Bound extension using the range known at the decision. A rising
        # market can stay above VWAP throughout the confirmation window.
        span = agent_replay._range(recent)
        if (bars[i][4]-span)*3*volume > total:
            return "vwap_extended"
        proof["range15"] = span
    elif low*3*volume > total:
        return "pullback"
    proof.update(vwap=total/(3*volume), pullback_low=low)


def _momentum(session, i, proof, side, quantity, *, fx):
    bars = session["bars"]
    typical = median(agent_replay._range(bars[j-4:j+1]) for j in (i-10, i-5, i))
    impulse = (bars[i][4]-bars[i-4][1])*(1 if side == "BUY" else -1)
    proof.update(typical_range=typical, impulse=impulse)
    if fx:
        if typical*quantity*100//session["scale"] < 2*proof["estimate"]:
            return "quiet"
    elif impulse*quantity*100//session["scale"] < proof["estimate"]:
        return "entry_impulse"
    if not 0 < impulse <= typical:
        return "impulse"


def _forex(session, i, proof, side, quantity, quotes):
    bars = session["bars"]
    at = bars[i][0]+MINUTE
    london = datetime.fromtimestamp(at/1000, LONDON)
    ny = london.astimezone(NEW_YORK)
    if not (8 <= london.hour < 16 and 8 <= ny.hour < 16):
        return "hours"
    if i < 14 or at-bars[i-14][0] != 15*MINUTE or bars[i][0] not in quotes:
        return "quote_gap"
    return _momentum(session, i, proof, side, quantity, fx=True)


def _assess(session, i, side, detail, result, quantity, quotes, variant):
    if len(detail["support"]) < result["required"]:
        return "agreement"
    aligned = variant in ("aligned","managed",*TARGET_RULES)
    if aligned and not {"M15", "H1"}.issubset(detail["support"]):
        return "local_trend"
    if session["venue"] == "FX":
        return _forex(session, i, detail, side, quantity, quotes)
    reason = _cash(session, i, detail, aligned=aligned)
    if not reason and variant in TARGET_RULES:
        return _momentum(session, i, detail, side, quantity, fx=False)
    return reason


def _prepare(session, row, settings, agreement, variants):
    pool = []
    schedules = agent_pairs.compare(session, **settings, agreement=agreement, pool=pool)
    row.update(schedules)
    if len(schedules) != len(PRIORITY):
        return
    fx = session["venue"] == "FX"
    rejected = Counter()
    for schedule in schedules.values():
        for reason in ("history","bias","trigger","edge","cost"):
            rejected[reason] += schedule["rejected"].get(reason, 0)
    checks = sum(s["checks"] for s in schedules.values())
    slots = sum(s["slots"] for s in schedules.values())
    quotes = agent_charges.spreads(session)
    evidence = None if fx else agent_participation.context(session)
    quantity = settings["quantity"]
    for variant, groups in variants.items():
        adaptive = variant in ("adaptive", "model")
        targeted = variant in TARGET_RULES
        result = row[variant] = dict(signals=[], rejected=rejected.copy(), cooldown=COOLDOWN,
            overlapping=0, cooling=0, horizon=HORIZON if fx else INDIA_HORIZON,
            required=4 if fx and not targeted else 3, checks=checks, slots=slots)
        if variant != "combined":
            result["available"] = fx or evidence is not None
            if variant == "managed" or targeted:
                result["reward_checks"] = []
            if variant == "model":
                result["decisions"] = []
            if evidence:
                result.update(sector=evidence[0], candidates=[])
        for i, side, key, proof in pool:
            detail = proof.copy()
            at = session["bars"][i][0]+MINUTE
            reason = _assess(session, i, side, detail, result, quantity, quotes, variant)
            if adaptive and evidence and reason in ("impulse", "entry_impulse"):
                result["candidates"].append(dict(at=at, key=key, reason=reason, **detail))
            if not reason and variant != "combined":
                if not fx:
                    reason = agent_participation.cash(session, i, detail, quantity, evidence)
                clearance = agent_participation.clearance(session, detail, quantity, adaptive=adaptive)
                reason = reason or clearance
                if "reward_checks" in result and not reason:
                    reason = agent_exits.screen(session, i, side, detail, quantity, result["horizon"],
                                                targeted=targeted, adaptive=adaptive)
                    result["reward_checks"].append(dict(at=at, key=key, side=side, reason=reason, **detail))
                if evidence:
                    result["candidates"].append(dict(at=at, key=key, reason=reason, **detail))
            if reason:
                result["rejected"][reason] += 1
                continue
            groups[fx, session["symbol"]][at].append((key, session, i, side, detail, result, quotes))


def _resolve(batches, settings, *, targeted=False, decide=None):
    # Same cash ticker across exchanges shares a position lock. Prices, fees
    # and balances still belong to the listing used for that particular fill.
    balances = defaultdict(lambda: settings["capital"])
    declined_at = {}
    free = ready = losses = 0
    quantity, override = settings["quantity"], settings["override"]
    for at, choices in sorted(batches.items()):
        if len({c[3] for c in choices}) > 1:
            for choice in choices:
                choice[5]["rejected"]["conflict"] += 1
            continue
        # Deterministic attribution, with no access to any fill or exit.
        ranked = sorted(choices, key=lambda c: (-PRIORITY[c[0]], c[1]["venue"] != "NSE"))
        key, session, i, side, proof, result, quotes = ranked[0]
        for other in ranked[1:]:
            other[5]["rejected"]["duplicate"] += 1
        if at < free:
            result["overlapping"] += 1
            continue
        if losses >= 2:
            result["rejected"]["paused"] += 1
            continue
        if at < ready:
            result["cooling"] += 1
            continue
        horizon = result["horizon"]
        if decide:
            # Only the model run can carry a prior decline. Batches are
            # chronological and isolated by symbol. No future fills are used.
            if session["venue"] == "FX" and side in declined_at and at-declined_at[side] <= COOLDOWN*MINUTE:
                proof["recent_decline"] = declined_at[side]
            verdict = decide(session, i, side, key, proof, quantity)
            result["decisions"].append(dict(at=at, key=key, side=side, **verdict))
            if verdict["action"] == "SKIP":
                declined_at[side] = at
                result["rejected"]["model_skip"] += 1
                continue
            proof.update(gross_target=verdict["target"], decision=verdict)
        if "reward_checks" in result:
            event = agent_exits.evaluate(session, i, side, proof, quantity, horizon, targeted=targeted)
        else:
            event, = agent_replay._schedule(session["bars"], [(i,side)], COOLDOWN, horizon)["signals"]
        proof.update(source=key, sources=[c[0] for c in ranked])
        event["pair"] = proof
        result["signals"].append(event)
        if "opening" not in event:
            # A later gap must not retroactively free this window.
            free = at+horizon*MINUTE
            ready = free+COOLDOWN*MINUTE
            continue
        duration = event.get("held",horizon)
        agent_charges.attach(session["venue"], [event], quotes, quantity, duration)
        reserve = event["reserve"] if override is None else override
        venue = session["venue"]
        if event["opening"]*quantity*100//session["scale"]+reserve > balances[venue]:
            for field in ("opening", "closing", "bps", "charges", "reserve", "spread_source",
                          "held", "exit_reason", "exit_mark"):
                event.pop(field, None)
            event["skip"] = "Insufficient balance"
            result["rejected"]["balance"] += 1
            continue
        free = at+duration*MINUTE
        ready = free+COOLDOWN*MINUTE
        gross = (event["closing"]-event["opening"])*(1 if side=="BUY" else -1)*quantity*100//session["scale"]
        net = gross-(sum(event["charges"].values()) if override is None else override)
        balances[venue] += net
        losses = losses+1 if net < 0 else 0
        if losses == 2:
            result["paused_at"] = free


def enrich(rows, read, cash, forex, agreement, *, decide=None):
    names = ("adaptive","model") if decide else ("combined","screened","aligned","managed","targeted","adaptive")
    variants = {name: defaultdict(lambda: defaultdict(list)) for name in names}
    for row in rows:
        settings = forex if row["venue"] == "FX" else cash
        _prepare(read(row["id"]), row, settings, agreement, variants)
    if decide:
        check(all(row.get("model",{}).get("available") for row in rows),
              "Missing five-frame or participation history. Choose a complete market.",409)
    for name, variant in variants.items():
        for (fx, _), batches in variant.items():
            _resolve(batches, forex if fx else cash, targeted=name in TARGET_RULES,
                     decide=decide if name == "model" else None)
