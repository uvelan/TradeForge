"""Chronological, shadow-only ranking of one fixed trial against no action.

One unit of predeclared risk is 10,000 bps. Each independent opportunity contributes
its net result after costs, including an explicit zero when the candidate stood aside.
Use the same resolved sample for the baseline comparison. Neither a qualified score
nor the uncertainty haircut constitutes a promotion test or an execution instruction.
"""

from collections import defaultdict
from math import isqrt
import re

from .paper_goals import session_id


POLICY = "SHADOW_SCORE_V1"
MAX_POINTS = 2048
MAX_BPS = 1_000_000_000
MIN_RESOLVED = 100
MIN_SESSIONS = 30
MAX_UNKNOWN_BPS = 1000
MIN_ADVANTAGE_BPS = 100
TURNOVER_COST_BPS = 10
_FIELDS = frozenset(("parent", "session", "decision_ms", "deadline_ms", "recorded_ms",
                     "net_bps", "baseline_bps", "traded"))


def _require(ok):
    if not ok:
        raise ValueError("Invalid shadow score evidence")


def _time(n):
    return type(n) is int and 0 <= n < 253_402_214_400_000


def _validate(point):
    _require(type(point) is dict and point.keys() == _FIELDS)
    _require(type(point["parent"]) is str and re.fullmatch("[a-f0-9]{64}", point["parent"]))
    _require(type(point["session"]) is str and type(point["traded"]) is bool)
    _require(all(_time(point[k]) for k in ("decision_ms", "deadline_ms", "recorded_ms")))
    for k in ("net_bps", "baseline_bps"):
        n = point[k]
        _require(n is None or type(n) is int and abs(n) <= MAX_BPS)
    _require(point["traded"] or point["net_bps"] in (None, 0))
    venue = point["session"].partition(":")[0]
    _require(venue in ("FX", "NSE", "BSE") and
             point["session"] == session_id({"venue": venue}, point["decision_ms"]))
    return venue


def _historical(p, at_ms):
    start, end = p["decision_ms"], p["deadline_ms"]
    # A closed entry window can be recorded with zero duration. Only an
    # unresolved or no-action pair can have such a horizon.
    empty = not p["traded"] and p["net_bps"] in (None, 0) and p["baseline_bps"] in (None, 0)
    return (start < end or start == end and empty) and end <= p["recorded_ms"] < at_ms


def _purge(points):
    # Closed outcome intervals share evidence even when they touch at a single
    # instant. Break simultaneous starts by immutable parent, never by outcome.
    last = -1
    for p in sorted(points, key=lambda v: (v["decision_ms"], v["parent"])):
        if p["decision_ms"] > last:
            yield p
            last = p["deadline_ms"]


def _ceil(a, b):
    return -(-a//b)


def _uncertainty(groups, n, total):
    """Ceiling of twice the session-cluster standard error for the opportunity mean.

    Each session contributes one residual sum (session_net - count * total/n).
    Use the finite-cluster correction G/(G-1), divide by n² for the variance of
    the mean, and scale to two standard errors. Keep all products exact.
    """
    g = len(groups)
    if g < 2:
        return None
    residuals = sum((n*net-count*total)**2 for count, net in groups.values())
    numerator = 4*g*residuals
    denominator = (g-1)*n**4
    return isqrt((numerator-1)//denominator)+1 if numerator else 0


def score(points: list[dict], *, at_ms: int) -> dict:
    """Score only a historical, single-venue batch at an exclusive publication cutoff.

    Purge overlaps before checking resolution. Missing either arm counts against
    coverage. A report with too few resolved parents, too few sessions, or more
    than 10% unknowns has no rank. The qualified hurdle is 0.01R after deducting
    uncertainty, additive peak-to-trough loss per opportunity and a fixed 0.001R
    per trade turnover haircut. The haircut is a research preference beyond costs.
    """
    _require(type(points) is list and len(points) <= MAX_POINTS and _time(at_ms))
    venues = {_validate(p) for p in points}
    _require(len(venues) <= 1)
    result = dict(policy=POLICY, order_authority=False, promotion_authority=False,
                  min_advantage_bps=MIN_ADVANTAGE_BPS, min_resolved=MIN_RESOLVED,
                  min_sessions=MIN_SESSIONS, max_unknown_bps=MAX_UNKNOWN_BPS,
                  submitted=len(points), purged=0, unknown=0, resolved=0, sessions=0, traded=0,
                  latest_decision_ms=None, latest_deadline_ms=None,
                  score_bps=None, unknown_bps=None, expectancy_bps=None, drawdown_bps=None,
                  turnover_bps=None, baseline_bps=None, improvement_bps=None, uncertainty_bps=None,
                  lower_bps=None, drawdown_penalty_bps=None, turnover_penalty_bps=None)
    if len({p["parent"] for p in points}) != len(points):
        return dict(result, reason="DUPLICATE_PARENT")
    if not all(_historical(p, at_ms) for p in points):
        return dict(result, reason="NOT_HISTORICAL")

    groups = defaultdict(lambda: [0, 0])
    total = peak = drawdown = baseline = trades = n = unknown = 0
    for point in _purge(points):
        net = point["net_bps"]
        if net is None or point["baseline_bps"] is None:
            unknown += 1
            continue
        # Processing an old backlog, a purged overlap or an unresolved comparison
        # must never advance the age of the historical evidence used for ranking.
        result.update(latest_decision_ms=point["decision_ms"], latest_deadline_ms=point["deadline_ms"])
        n += 1
        total += net
        peak = max(peak, total)
        drawdown = max(drawdown, peak-total)
        baseline += point["baseline_bps"]
        trades += int(point["traded"])
        group = groups[point["session"]]
        group[0] += 1
        group[1] += net

    retained = n+unknown
    result.update(resolved=n, sessions=len(groups), traded=trades, purged=len(points)-retained,
                  unknown=unknown, unknown_bps=_ceil(unknown*10000, retained) if retained else None)
    # Round all benefits down and costs up. Negative results remain visible.
    if n:
        uncertainty = _uncertainty(groups, n, total)
        result.update(expectancy_bps=total//n, baseline_bps=baseline//n, improvement_bps=(total-baseline)//n,
                      uncertainty_bps=uncertainty, lower_bps=total//n-uncertainty if uncertainty is not None else None,
                      drawdown_bps=drawdown, drawdown_penalty_bps=_ceil(drawdown, n),
                      turnover_bps=_ceil(trades*10000, n), turnover_penalty_bps=_ceil(trades*TURNOVER_COST_BPS, n))
    if retained and unknown*10000 > retained*MAX_UNKNOWN_BPS:
        return dict(result, reason="TOO_MANY_UNKNOWN")
    if n < MIN_RESOLVED:
        return dict(result, reason="INSUFFICIENT_EVIDENCE")
    if len(groups) < MIN_SESSIONS:
        return dict(result, reason="INSUFFICIENT_SESSIONS")
    value = result["lower_bps"]-result["drawdown_penalty_bps"]-result["turnover_penalty_bps"]
    return dict(result, score_bps=value, reason="QUALIFIED" if value >= MIN_ADVANTAGE_BPS else "NO_ADVANTAGE")
