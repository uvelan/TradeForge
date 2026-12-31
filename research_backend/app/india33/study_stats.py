"""Qualification of paired, chronological, reconciled primary units in basis points."""

import math

import numpy as np

from .study_contract import RULES, Feasibility, digest


def check_plan(p):
    if (
        p.horizon not in RULES
        or p.objective not in ("improvement", "protection")
        or any(type(x) is not int for x in (p.seed, p.block, p.dependence, p.endpoints, p.simulations))
        or not 1 <= p.dependence <= p.block
        or p.seed < 0
        or p.endpoints < 4
        or p.simulations < 100
        or not math.isfinite(p.tail_gain_bp)
        or p.tail_gain_bp <= 0
    ):
        raise ValueError("Invalid pre-registration")


def _coverage(counts):
    return (
        isinstance(counts, (list, tuple))
        and bool(counts)
        and all(
            isinstance(pair, (list, tuple))
            and len(pair) == 2
            and all(type(x) is int for x in pair)
            and 100 <= pair[1] <= pair[0]
            and (pair[0] - pair[1]) * 100 < 3 * pair[0]
            for pair in counts
        )
    )


def feasible(panel):
    p, blind = panel.plan, panel.feasibility
    check_plan(p)
    return (
        blind.plan_digest == digest(p)
        and type(blind.complete_units) is int
        and len(blind.training_digest) == 64
        and blind.complete_units == len(panel.units) >= p.minimum
        and type(blind.joint_successes) is int
        and 0.8 * p.simulations <= blind.joint_successes <= p.simulations
        and (
            p.horizon != "intraday"
            or (_coverage(blind.coverage) and sum(n for n, _ in blind.coverage) == len(panel.parents))
        )
    )


def _interval(o):
    if o.fees_bp < 0 or not math.isfinite(o.fees_bp):
        raise ValueError("Unverified fees")
    if o.status in {"abstain", "no-fill"}:
        if o.gross_bp not in (None, 0):
            raise ValueError("Unexpected fill")
        return -o.fees_bp, -o.fees_bp, True
    if o.status in {"priced", "settled"}:
        if o.gross_bp is None or not math.isfinite(o.gross_bp):
            raise ValueError("Missing valuation")
        return o.gross_bp - o.fees_bp, o.gross_bp - o.fees_bp, True
    if o.status not in {"missing", "blocked", "open", "triggered", "awaiting-valuation", "disputed"}:
        raise ValueError("Unknown disposition")
    if o.lower_bp is None or o.upper_bp is None or len(o.evidence_digest) != 64:
        return None, None, False
    if not (math.isfinite(o.lower_bp) and math.isfinite(o.upper_bp) and o.lower_bp <= o.upper_bp):
        raise ValueError("Invalid bounds")
    return o.lower_bp - o.fees_bp, o.upper_bp - o.fees_bp, False


def paired(control, trial):
    """Fixed opportunity attribution only. Unresolved paths block portfolio inference."""
    if not control or len(control) != len(trial):
        raise ValueError("Incomplete enrollment")
    lo, hi, matched = [], [], []
    covered = [0, 0]
    for a, b in zip(control, trial, strict=True):
        al, ah, known_a = _interval(a)
        bl, bh, known_b = _interval(b)
        covered[0] += known_a
        covered[1] += known_b
        if known_a and known_b:
            matched.append(bl - ah)
        if al is not None and bl is not None:
            lo.append(bl - ah)
            hi.append(bh - al)
    n = len(control)
    return {
        "denominator": n,
        "matched": len(matched),
        "outstanding": n - len(matched),
        "coverage": covered,
        "asymmetric": sum(covered) - 2 * len(matched),
        "matched_bp": math.fsum(matched) / len(matched) if matched else None,
        "lower_bp": math.fsum(lo) / n if len(lo) == n else None,
        "upper_bp": math.fsum(hi) / n if len(hi) == n else None,
        "inconclusive": len(matched) != n,
    }


def tail(values, block):
    """5% loss and complete blocks with one or more tail-unit equivalents."""
    loss = np.maximum(-np.asarray(values, dtype=float), 0)
    n = len(loss)
    if not n or block < 1 or not np.isfinite(loss).all():
        raise ValueError("Invalid tail")
    q = n / 20
    boundary = np.sort(loss)[-math.ceil(q)]
    above = loss > boundary
    ties = loss == boundary
    weights = above + ties * ((q - above.sum()) / ties.sum())
    totals = weights[: n // block * block].reshape(-1, block).sum(axis=1)
    return float(loss @ weights / q), int((totals >= 1).sum())


def _loss(draws):
    n = draws.shape[1]
    k, remainder = divmod(n, 20)
    ordered = np.partition(np.maximum(-draws, 0), n - k - 1, axis=1)
    return (ordered[:, n - k :].sum(axis=1) + remainder / 20 * ordered[:, n - k - 1]) / (n / 20)


def _indices(generator, source_size, n, block, draws):
    starts = generator.integers(0, source_size - block + 1, (draws, math.ceil(n / block)))
    return (starts[:, :, None] + np.arange(block)).reshape(draws, -1)[:, :n]


def bounds(p, control, trial, block):
    """Nearest-rank adjusted lower limits. A single unstable ratio invalidates the run."""
    check_plan(p)
    a, b = np.asarray(control, dtype=float), np.asarray(trial, dtype=float)
    n = len(a)
    if (
        block not in (p.block, 2 * p.block)
        or n < p.minimum
        or len(b) != n
        or not np.isfinite(a).all()
        or not np.isfinite(b).all()
        or (p.objective == "protection" and tail(a, block)[0] <= 1)
    ):
        return None
    generator = np.random.default_rng([p.seed, block])
    results = np.empty((2, p.draws))
    batch = max(1, min(1024, 500_000 // n))
    for i in range(0, p.draws, batch):
        indices = _indices(generator, n, n, block, min(batch, p.draws - i))
        x, y = a[indices], b[indices]
        base, test = _loss(x), _loss(y)
        if p.objective == "protection" and (base <= 1).any():
            return None
        results[0, i : i + batch] = (y - x).mean(axis=1)
        results[1, i : i + batch] = base - test if p.objective == "improvement" else 1 - test / base
    rank = math.ceil(p.draws / (20 * p.endpoints)) - 1
    if not np.isfinite(results).all():
        return None
    return tuple(map(float, np.partition(results, rank, axis=1)[:, rank]))


def clears(p, lower_return, lower_tail):
    check_plan(p)
    if p.objective == "improvement":
        return lower_return > RULES[p.horizon][2] and lower_tail >= 0
    return lower_return >= 0 and lower_tail >= 0.1


def training_power(p, training_pairs, n, coverage):
    """Bootstrap a frozen training alternative, never a holdout.

    Supply the paired nuisance simulation at the exact registered effect sizes.
    Validate both targets before resampling entire time blocks together.
    """
    check_plan(p)
    pairs = np.asarray(training_pairs, dtype=float)
    if pairs.ndim != 2 or pairs.shape[1] != 2 or len(pairs) < 2 * p.block or n < p.minimum:
        raise ValueError("Incomplete training")
    control, trial = pairs.T
    gain = RULES[p.horizon][2] * (2 if p.objective == "improvement" else 1)
    loss = tail(control, p.block)[0]
    reduction = p.tail_gain_bp if p.objective == "improvement" else 0.2 * loss
    if not math.isclose(float((trial - control).mean()), gain) or not math.isclose(
        loss - tail(trial, p.block)[0], reduction
    ):
        raise ValueError("Training alternative changed")
    generator = np.random.default_rng([p.seed, 0])
    successes = 0
    for _ in range(p.simulations):
        sample = _indices(generator, len(control), n, p.block, 1)[0]
        a, b = control[sample], trial[sample]
        for length in (p.block, 2 * p.block):
            if min(tail(arm, length)[1] for arm in (a, b)) < 5:
                break
            bound = bounds(p, a, b, length)
            if bound is None or not clears(p, *bound):
                break
        else:
            successes += 1
    return Feasibility(digest(training_pairs), n, coverage, successes, digest(p))


def _wealth(values):
    """Compound unit returns without allowing a wiped-out path to restart."""
    with np.errstate(over="ignore", under="ignore", invalid="ignore"):
        nav = np.cumprod(np.r_[1, 1 + values / 10_000])
    if not np.isfinite(nav).all() or (nav <= 0).any():
        return None
    return float(nav[-1]), float(np.max(1 - nav / np.maximum.accumulate(nav)))


def qualify(panel, control, trial, checks, *, actual_coverage=None):
    """Complete adverse portfolio paths only. Unknown path dependence requires HOLD."""
    p = panel.plan
    a, b = np.asarray(control, dtype=float), np.asarray(trial, dtype=float)
    report = {
        "objective": p.objective,
        "enabled": False,
        "units": len(a),
        "bounds": {},
    }

    def finish(verdict, reason):
        return dict(report, verdict=verdict, reasons=[reason])

    if checks.breach is True or checks.exposure_breach is True:
        return finish("FAIL", "Safety, evidence or risk breach")
    blocks = checks.independent_blocks
    if (
        not all(type(x) is bool for x in (checks.complete, checks.breach, checks.exposure_breach, checks.cost_breach))
        or not isinstance(blocks, tuple)
        or len(blocks) != 2
        or any(type(x) is not int or x < 0 for x in blocks)
        or type(checks.regimes) is not int
        or checks.regimes < 0
        or not all(
            type(x) in (int, float) and math.isfinite(x) and x >= 0
            for x in (checks.exposure, checks.turnover, checks.fees_bp)
        )
    ):
        return finish("HOLD", "Invalid evidence metadata")
    report.update(turnover=checks.turnover, fees_bp=checks.fees_bp, exposure=checks.exposure)
    if (
        not checks.complete
        or a.ndim != 1
        or b.ndim != 1
        or len(a) != len(b)
        or len(a) != len(panel.units)
        or not len(a)
        or not np.isfinite(a).all()
        or not np.isfinite(b).all()
    ):
        return finish("HOLD", "Incomplete reconciled path")
    baseline, candidate = _wealth(a), _wealth(b)
    if baseline is None or candidate is None or checks.cost_breach or candidate[0] <= 1 or candidate[1] > baseline[1]:
        return finish("FAIL", "Absolute result, drawdown or cost limit")
    report["normalized_bp"] = float(b.mean() / checks.exposure) if checks.exposure else None
    if not feasible(panel) or not checks.exposure or (p.horizon != "intraday" and checks.regimes < 2):
        return finish("HOLD", "Insufficient evidence or power")
    if p.horizon == "intraday" and (
        not _coverage(actual_coverage) or [n for n, _ in actual_coverage] != [n for n, _ in panel.feasibility.coverage]
    ):
        return finish("HOLD", "Actual priced coverage")
    for j, length in enumerate((p.block, 2 * p.block)):
        if min(checks.independent_blocks[j], tail(a, length)[1], tail(b, length)[1]) < 5:
            return finish("HOLD", "Insufficient independent tail blocks")
        limits = bounds(p, a, b, length)
        report["bounds"][str(length)] = limits
        if limits is None or not clears(p, *limits):
            return finish("HOLD", "Unstable or inadequate adjusted bounds")
    return finish("PASS", "Research objective only")
