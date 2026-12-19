"""Pure eligibility check for staging one preregistered MOVE filter.

The caller verifies the receipt chain and code replay, matches the current
profile, tick size, account terms and ledger, and observes the next session
boundary. STAGE never grants execution authority or changes an open position.
"""
from datetime import datetime, timedelta
import re

from . import walk_forward as walk
from .markets.contracts import digest, valid_symbol

MAX_AGE_MS = 6*60*60*1000
MAX_HOLDOUT_AGE_MS = 7*24*60*60*1000
SESSIONS, TRIALS, CAP = 150, 13, 12
TICKS = {"FX":20, "NSE":3, "BSE":3}


def _number(value, low=0, high=2**53-1):
    return type(value) is int and low <= value <= high


def _key(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}",value) is not None


def permits(venue, tick_size, terms, bid_change):
    """Apply only the approved magnitude test to a scaled, on-tick bid move."""
    if (type(venue) is not str or venue not in TICKS or not _number(tick_size,1,10**8)
            or venue == "FX" and 10 % tick_size
            or type(terms) is not dict or terms.keys() != {"min_move","max_spread","peer"}
            or terms["peer"] is not None or terms["max_spread"] is not None
            or not _number(terms["min_move"],1) or terms["min_move"] != TICKS[venue]*tick_size
            or not _number(bid_change,1-10**12,10**12-1) or bid_change % tick_size):
        raise ValueError("Invalid MOVE rule or price evidence")
    return abs(bid_change) >= terms["min_move"]


def _session(venue, stamp):
    # Same civil day and FX opening-date convention as paper_goals, without
    # importing its account stack into this pure decision.
    local = datetime.fromtimestamp(stamp//1000,walk._NY if venue=="FX" else walk._IST)
    day = local.date()
    if venue == "FX":
        if local.hour < 17:
            day -= timedelta(days=1)
        if day.weekday() in (4,5):
            day -= timedelta(days=day.weekday()-3)
    return f"{venue}:{day.isoformat()}"


def _compatible(plan):
    venue = plan["venue"]
    fx = venue == "FX"
    symbol, issuer = plan["symbol"], plan["issuer"]
    if (type(venue) is not str or venue not in TICKS or type(symbol) is not str
            or not valid_symbol(venue,symbol) or type(issuer) is not str
            or plan["identity"] != digest([venue,issuer])
            or plan["account"] != ("desk_fx_v1" if fx else "desk_india_v1")):
        return False
    if fx:
        if issuer != symbol or symbol not in ("EURUSD","GBPUSD","AUDUSD","NZDUSD"):
            return False
    elif not re.fullmatch("IN[A-Z0-9]{9}[0-9]",issuer):
        return False
    for field,expected in (("trials",TRIALS),("sessions",SESSIONS),("cap",CAP),("bucket_ms",1_800_000)):
        if type(plan[field]) is not int or plan[field] != expected:
            return False
    if digest(plan["policy"]) != digest(walk.policy()):
        return False
    challenger = plan["challenger"]
    if (type(challenger) is not dict or challenger.keys() != {"id","version","definition","terms"}
            or not _key(challenger["id"]) or not _key(challenger["definition"])
            or challenger["version"] != ("FX_GAP_V1_MOVE" if fx else "CASH_TREND_V1_MOVE")):
        return False
    # The protocol carries the threshold in scaled price units. Binding the
    # inferred tick to the current instrument remains a caller obligation.
    terms = challenger["terms"]
    move = terms["min_move"]
    if not _number(move,1):
        return False
    try:
        return permits(venue,move//TICKS[venue],terms,move)
    except ValueError:
        return False


def _bands(report, plan, at):
    windows = report["windows"]
    if type(windows) is not list or len(windows) != 3:
        return "INSUFFICIENT"
    bands = [report["development"],*windows,report["holdout"]]
    previous = None
    venue = plan["venue"]
    for band in bands:
        if (not _number(band["sessions"],30,30) or not _number(band["resolved"],30,30*CAP)
                or not _number(band["shadow_sessions"],0,30)):
            return "INSUFFICIENT"
        start, end, known = band["start_ms"],band["end_ms"],band["known_through_ms"]
        if (not _number(start,plan["registered_ms"]+1,at-1) or not _number(end,start+1,at-1)
                or not _number(known,end,at-1) or band["first_session"] != _session(venue,start)
                or band["last_session"] != _session(venue,end)
                or not plan["session"] < band["first_session"] < band["last_session"] < _session(venue,at)):
            return "INVALID_EVIDENCE"
        if previous:
            if (start <= max(previous["end_ms"]+walk.EMBARGO_MS,previous["known_through_ms"])
                    or band["first_session"] <= previous["last_session"]
                    or any(band["train_"+k] != previous[k] for k in
                           ("first_session","last_session","sessions","resolved","known_through_ms"))):
                return "INVALID_EVIDENCE"
        previous = band
    total = report["overall"]
    for key in ("sessions","resolved","shadow_sessions","traded"):
        if not _number(total[key]) or total[key] != sum(b[key] for b in bands[1:]):
            return "INVALID_EVIDENCE"
    if (not _number(report["sessions"],walk.MIN_SESSIONS) or not _number(report["resolved"],walk.MIN_RESOLVED)
            or not _number(report["shadow_sessions"],walk.MIN_SHADOW)):
        return "INSUFFICIENT"
    if (any(report[k] != total[k] for k in ("resolved","sessions","shadow_sessions"))
            or not _number(report["purged"]) or not _number(report["embargoed"])
            or report["submitted"] != (bands[0]["resolved"]+total["resolved"]
                                        +report["purged"]+report["embargoed"])):
        return "INVALID_EVIDENCE"
    for metrics in [*bands[1:],total]:
        if (not _number(metrics["traded"],1,metrics["resolved"])
                or not _number(metrics["baseline_bps"],-walk.MAX_BPS,walk.MAX_BPS)
                or not all(_number(metrics[k],1) for k in (
                    "expectancy_bps","improvement_bps","stress_bps","stress_improvement_bps"))
                or metrics["stress_bps"] > metrics["expectancy_bps"]
                or metrics["stress_improvement_bps"] > metrics["improvement_bps"]
                or not all(_number(metrics[k],0,walk.DRAWDOWN_LIMIT) for k in (
                    "drawdown_bps","stress_drawdown_bps"))):
            return "REVIEW_FAILED"
    return "STAGE"


def _assess(doc, plan, matched, enabled, compatible, now):
    if (type(enabled) is not bool or type(compatible) is not bool
            or matched is not None and type(matched) is not bool):
        return "INVALID_EVIDENCE"
    if not enabled:
        return "DISABLED"
    report = doc["report"]
    if (doc["mode"] != "FORWARD" or plan["mode"] != "FORWARD" or report.get("mode","FORWARD") != "FORWARD"
            or any(obj["order_authority"] is not False or obj["promotion_authority"] is not False
                   for obj in (doc,plan,report))):
        return "INVALID_EVIDENCE"
    if matched is None:
        return "ARCHIVED"
    if not matched:
        return "INVALID_EVIDENCE"
    if not compatible or not _compatible(plan):
        return "INCOMPATIBLE"
    at, registered = doc["at_ms"],plan["registered_ms"]
    if (not walk._stamp(now) or not walk._stamp(at) or not walk._stamp(registered)
            or not registered < at <= now or not walk._stamp(report["as_of_ms"]) or report["as_of_ms"] != at
            or not walk._stamp(doc["registered_ms"]) or doc["registered_ms"] != registered
            or plan["session"] != _session(plan["venue"],registered)
            or any(doc[k] != plan[k] for k in ("venue","symbol"))
            or not all(_key(plan[k]) for k in ("terms","settings","controls","signature","implementation"))
            or not _key(doc["protocol"]) or not _key(doc["tail"])
            or report["policy"] != walk.VERSION or not _number(report["trials"],TRIALS,TRIALS)):
        return "INVALID_EVIDENCE"
    if now-at > MAX_AGE_MS or _session(doc["venue"],at) != _session(doc["venue"],now):
        return "STALE"
    audit = doc["audit"]
    if (not _key(audit["head"]) or not _key(audit["controls"])
            or any(audit.get(flag,False) is not False for flag in ("order_authority","promotion_authority"))
            or type(audit["study_error"]) is not bool or type(audit["actual"]) is not list
            or not _number(report["submitted"],0,SESSIONS*CAP)
            or len(audit["actual"]) != report["submitted"]):
        return "INVALID_EVIDENCE"
    if audit["study_error"]:
        return "REVIEW_FAILED"
    if report["verdict"] == "UNKNOWN" or any(v is None for v in audit["actual"]):
        return "INSUFFICIENT"
    if not all(_number(v,1-2**53) for v in audit["actual"]):
        return "INVALID_EVIDENCE"
    # A recently sealed backlog must not revive an old holdout. Allow a
    # calendar week for the next dated session, including holiday closures.
    if report["holdout"] is not None:
        end = report["holdout"]["end_ms"]
        if not _number(end,registered+1,at-1):
            return "INVALID_EVIDENCE"
        if at-end > MAX_HOLDOUT_AGE_MS:
            return "STALE"
    if report["verdict"] == "FAIL":
        return "DRIFT" if report["drift"] is True and "DRIFT" in report["reasons"] else "REVIEW_FAILED"
    if (report["verdict"] != "PASS" or report["reason"] != "PASSED" or report["reasons"] != []
            or report["drift"] is not False):
        return "INVALID_EVIDENCE"
    if (report["submitted"] < SESSIONS or not _number(report["unknown"],0,0)
            or not _number(report["unknown_bps"],0,0)):
        return "INSUFFICIENT"
    if (not _number(report["lower_bps"],1) or not _number(report["no_action_lower_bps"],1)
            or not _number(report["uncertainty_bps"])
            or report["uncertainty_bps"] != max(0,report["overall"]["improvement_bps"]-report["lower_bps"])):
        return "REVIEW_FAILED"
    return _bands(report,plan,at)


def assess(doc, plan, *, matched, enabled, compatible, now_ms):
    """Return STAGE or a fixed retention reason. Never emit raw input data."""
    try:
        return _assess(doc,plan,matched,enabled,compatible,now_ms)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError, OSError, RecursionError):
        return "INVALID_EVIDENCE"
