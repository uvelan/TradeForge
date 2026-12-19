"""Pure review of one fixed, already scored intraday challenger.

The caller reserves an untouched holdout, pins the instrument, challenger,
trial family, baseline and source evidence, and enforces single use. This
module cannot search, fit, promote or execute. Outcomes are after costs in
basis points of risk. No trade is an explicit zero, never a missing quote.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from random import Random
import re
from zoneinfo import ZoneInfo

VERSION = "M1_WALK_FORWARD_V1"
MAX_POINTS, MAX_TRIALS = 2048, 32
MIN_RESOLVED, MIN_SESSIONS, MIN_SHADOW = 100, 30, 20
MIN_BAND_SESSIONS = 5
DRAWDOWN_LIMIT = 100_000
EMBARGO_MS = 60_000
DRAWS, SEED = 8192, 0x54524631
MAX_BPS = 10**9
_FIELDS = {"parent","session","decision_ms","deadline_ms","recorded_ms","known_ms",
           "net_bps","baseline_bps","traded","shadow","cost_bps","ledger_ok"}
_NY = ZoneInfo("America/New_York")
_IST = timezone(timedelta(hours=5, minutes=30))


def policy():
    """A fresh JSON record of fixed settings. Mutating a copy cannot change a gate."""
    return dict(version=VERSION, max_points=MAX_POINTS, max_trials=MAX_TRIALS, default_trials=13,
                min_resolved=MIN_RESOLVED, min_sessions=MIN_SESSIONS, min_shadow_sessions=MIN_SHADOW,
                min_band_sessions=MIN_BAND_SESSIONS, validation_windows=3, split="FIVE_WHOLE_SESSION_BANDS",
                development="ROLLING_PRIOR_BAND", holdout="FINAL_BAND", scored="OUT_OF_SAMPLE_ONLY",
                embargo_ms=EMBARGO_MS, max_unknown=0, drawdown_limit_bps=DRAWDOWN_LIMIT,
                stress="ADDITIONAL_DECLARED_COST_PER_TRADE", drift="HOLDOUT_ADVANTAGE_BELOW_HALF",
                resampling="PAIRED_WHOLE_SESSIONS", resamples=DRAWS, seed=SEED,
                rng="MT19937_GETRANDBITS32_REJECTION", confidence_bps=9500,
                correction="BONFERRONI_TRIALS_X_TWO_BENCHMARKS", minimum_lower_bps=1, minimum_window_bps=1,
                tail_fraction_bps=500, order_authority=False, promotion_authority=False)


def _check(ok):
    if not ok:
        raise ValueError("Invalid walk-forward evidence")


def _stamp(n):
    return type(n) is int and 0 <= n < 253_402_214_400_000


def _validate(p):
    _check(type(p) is dict and p.keys() == _FIELDS)
    _check(type(p["parent"]) is str and re.fullmatch("[a-f0-9]{64}",p["parent"]))
    _check(all(type(p[k]) is bool for k in ("traded","ledger_ok","shadow")))
    _check(all(_stamp(p[k]) for k in ("decision_ms","deadline_ms","recorded_ms","known_ms")))
    _check(type(p["cost_bps"]) is int and 0 <= p["cost_bps"] <= MAX_BPS)
    for key in ("net_bps","baseline_bps"):
        value = p[key]
        _check(value is None or type(value) is int and abs(value) <= MAX_BPS)
    _check(p["traded"] or p["net_bps"] in (None,0))
    _check(type(p["session"]) is str)
    venue = p["session"].partition(":")[0]
    _check(venue in ("FX","NSE","BSE"))
    # Same session convention as paper_goals.session_id, without importing
    # the account or provider stack. The FX opening date spans UTC midnight.
    local = datetime.fromtimestamp(p["decision_ms"]//1000, _NY if venue=="FX" else _IST)
    day = local.date()
    if venue == "FX":
        if local.hour < 17:
            day -= timedelta(days=1)
        if day.weekday() in (4,5):
            day -= timedelta(days=day.weekday()-3)
    _check(p["session"] == f"{venue}:{day.isoformat()}")
    return venue


def _unknown(p):
    return (p["net_bps"] is None or p["baseline_bps"] is None
            or p["deadline_ms"] == p["decision_ms"])


def _screen(points, as_of):
    if len({p["parent"] for p in points}) < len(points):
        return "DUPLICATE_PARENT"
    for p in points:
        start, end = p["decision_ms"], p["deadline_ms"]
        if not start <= end <= p["recorded_ms"] < as_of:
            return "NOT_HISTORICAL"
        if start == end and (p["traded"] or p["net_bps"] not in (0,None) or p["baseline_bps"] not in (0,None)):
            return "INVALID_HORIZON"
    if any(p["known_ms"] > p["decision_ms"] for p in points):
        return "LATE_SOURCE"
    if not all(p["ledger_ok"] for p in points):
        return "LEDGER_ERROR"
    return None


def _bands(points, report):
    # Assign sessions before inspecting outcomes. Keep touching intervals and
    # delayed publications out of later folds, even when the prior pair is unknown.
    sessions = list(dict.fromkeys(p["session"] for p in points))
    retained = defaultdict(list)
    deadline = embargo = -1
    for p in points:
        if p["decision_ms"] <= deadline:
            report["purged"] += 1
        elif p["decision_ms"] <= embargo:
            report["embargoed"] += 1
        else:
            deadline = p["deadline_ms"]
            embargo = max(deadline+EMBARGO_MS, p["recorded_ms"])
            if not _unknown(p):
                retained[p["session"]].append(p)
    edges = [len(sessions)*i//5 for i in range(6)]
    return [[p for day in sessions[a:b] for p in retained[day]] for a,b in zip(edges,edges[1:])]


def _drawdown(values):
    total = peak = trough = 0
    for value in values:
        total += value
        peak = max(peak,total)
        trough = max(trough,peak-total)
    return trough


def _groups(rows):
    groups = defaultdict(list)
    for p in rows:
        groups[p["session"]].append(p)
    return list(groups.values())


def _metrics(rows):
    n = len(rows)
    groups = _groups(rows)
    trades = sum(p["traded"] for p in rows)
    result = dict(first_session=rows[0]["session"] if n else None, last_session=rows[-1]["session"] if n else None,
                  start_ms=rows[0]["decision_ms"] if n else None, end_ms=rows[-1]["deadline_ms"] if n else None,
                  known_through_ms=max((p["recorded_ms"] for p in rows),default=None),
                  resolved=n, sessions=len(groups), traded=trades,
                  shadow_sessions=sum(all(p["shadow"] for p in group) for group in groups),
                  expectancy_bps=None, baseline_bps=None, improvement_bps=None, stress_bps=None,
                  stress_improvement_bps=None, drawdown_bps=None, baseline_drawdown_bps=None,
                  stress_drawdown_bps=None, worst_day_bps=None, tail_bps=None, turnover_bps=None,
                  no_trade_bps=None, concentration_bps=None)
    if not n:
        return result
    net = [r["net_bps"] for r in rows]
    baseline = [r["baseline_bps"] for r in rows]
    stress = [r["net_bps"]-(r["cost_bps"] if r["traded"] else 0) for r in rows]
    tail = (n+19)//20  # Worst 5%, including at least one result.
    return dict(result, expectancy_bps=sum(net)//n, baseline_bps=sum(baseline)//n,
                improvement_bps=(sum(net)-sum(baseline))//n, stress_bps=sum(stress)//n,
                stress_improvement_bps=(sum(stress)-sum(baseline))//n,
                drawdown_bps=_drawdown(net), baseline_drawdown_bps=_drawdown(baseline),
                stress_drawdown_bps=_drawdown(stress), tail_bps=sum(sorted(net)[:tail])//tail,
                worst_day_bps=min(sum(r["net_bps"] for r in group) for group in groups),
                turnover_bps=(trades*10000+n-1)//n, no_trade_bps=(n-trades)*10000//n,
                concentration_bps=(max(map(len,groups))*10000+n-1)//n)


def _resample(rows, trials):
    """One-sided lower percentiles for both controls, with common paired draws.

    Retain each session's own opportunity count. Resample whole sessions with
    replacement. No single observation is ever re-paired to another control.
    The conservative order statistic rounds the adjusted tail rank down.
    """
    blocks = [(len(g),sum(p["net_bps"] for p in g),
               sum(p["net_bps"]-p["baseline_bps"] for p in g)) for g in _groups(rows)]
    count = len(blocks)
    # A local seeded generator makes the same draws for different trial
    # budgets. Reject the short final bucket to avoid modulo bias.
    bits = Random(SEED).getrandbits
    limit = (2**32//count)*count
    paired, absolute = [], []
    for _ in range(DRAWS):
        n = net = delta = 0
        for _ in range(count):
            raw = bits(32)
            while raw >= limit:
                raw = bits(32)
            size, value, difference = blocks[raw%count]
            n += size
            net += value
            delta += difference
        paired.append(delta//n)
        absolute.append(net//n)
    rank = DRAWS//(20*2*trials)-1
    return sorted(paired)[rank], sorted(absolute)[rank]


def _finish(report, verdict, reasons):
    return dict(report, verdict=verdict, reason=reasons[0] if reasons else "PASSED", reasons=reasons)


def validate(points, *, as_of_ms, trials=13):
    """Validate one predeclared challenger on a bounded single-instrument cut.

    The first band is development only. For each next band the prior band
    provides the rolling reference, with no adjustment of the frozen rule.
    The final band remains separate in the report. All gates and bootstrap
    settings must be reserved before the caller opens any holdout outcomes.
    """
    _check(type(points) is list and len(points) <= MAX_POINTS and _stamp(as_of_ms))
    _check(type(trials) is int and 1 <= trials <= MAX_TRIALS)
    _check(len({_validate(p) for p in points}) <= 1)
    report = dict(policy=VERSION,order_authority=False,promotion_authority=False,
                  as_of_ms=as_of_ms,trials=trials,submitted=len(points),purged=0,embargoed=0,
                  unknown=0,unknown_bps=None,resolved=0,sessions=0,shadow_sessions=0,
                  development=None,windows=[],holdout=None,overall=None,drift=None,
                  lower_bps=None,no_action_lower_bps=None,uncertainty_bps=None)
    ordered = sorted(points,key=lambda p:(p["decision_ms"],p["parent"]))
    error = _screen(ordered,as_of_ms)
    if error:
        return _finish(report,"FAIL",[error])
    if not ordered:
        return _finish(report,"UNKNOWN",["INSUFFICIENT_EVIDENCE"])
    report["unknown"] = sum(map(_unknown,ordered))
    report["unknown_bps"] = (report["unknown"]*10000+len(points)-1)//len(points)
    bands = _bands(ordered,report)
    measures = [_metrics(rows) for rows in bands]
    for i in range(1,5):
        prev = measures[i-1]
        measures[i].update(train_first_session=prev["first_session"],train_last_session=prev["last_session"],
                           train_resolved=prev["resolved"],train_sessions=prev["sessions"],
                           train_known_through_ms=prev["known_through_ms"])
    scored = [p for band in bands[1:] for p in band]
    overall = _metrics(scored)
    report.update(development=measures[0],windows=measures[1:4],holdout=measures[4],overall=overall,
                  **{name:overall[name] for name in ("resolved","sessions","shadow_sessions")})
    missing = []
    if report["unknown"]:
        missing.append("UNRESOLVED_PAIRS")
    if report["resolved"] < MIN_RESOLVED:
        missing.append("INSUFFICIENT_EVIDENCE")
    if report["sessions"] < MIN_SESSIONS:
        missing.append("INSUFFICIENT_SESSIONS")
    if report["shadow_sessions"] < MIN_SHADOW:
        missing.append("INSUFFICIENT_SHADOW")
    if any(m["sessions"] < MIN_BAND_SESSIONS for m in measures):
        missing.append("INSUFFICIENT_WINDOWS")
    if missing:
        return _finish(report,"UNKNOWN",missing)

    paired, absolute = _resample(scored,trials)
    validation = [p for b in bands[1:4] for p in b]
    last = measures[4]
    # Compare exact means. Flooring can hide or invent a 50% deterioration.
    prior_delta = sum(p["net_bps"]-p["baseline_bps"] for p in validation)
    holdout_delta = sum(p["net_bps"]-p["baseline_bps"] for p in bands[4])
    drift = prior_delta > 0 and 2*holdout_delta*len(validation) < prior_delta*len(bands[4])
    report.update(lower_bps=paired, no_action_lower_bps=absolute, drift=drift,
                  uncertainty_bps=max(0,overall["improvement_bps"]-paired))
    failures = []
    if max(overall["drawdown_bps"],overall["stress_drawdown_bps"]) > DRAWDOWN_LIMIT:
        failures.append("DRAWDOWN_LIMIT")
    if any(min(m["expectancy_bps"],m["improvement_bps"]) <= 0 for m in measures[1:4]):
        failures.append("WINDOW_UNSTABLE")
    if min(last["expectancy_bps"],last["improvement_bps"]) <= 0:
        failures.append("HOLDOUT_FAILED")
    if any(min(m["stress_bps"],m["stress_improvement_bps"]) <= 0 for m in measures[1:]):
        failures.append("STRESS_FAILED")
    if paired <= 0:
        failures.append("NONPOSITIVE_LOWER")
    if absolute <= 0:
        failures.append("NO_ACTION_LOWER")
    if drift:
        failures.append("DRIFT")
    return _finish(report,"FAIL" if failures else "PASS",failures)
