"""Offline-only audit for the four USD-quoted, 100-point comparison books.

The model ranks entries on another horizon. A raw score is not a paper
profit estimate. Keep the trained features and cutoff intact. Vetoes below
cannot authorize execution, rescale the stop or override a model rejection.
"""

import math
from datetime import date

from scripts.ai_risk import LIMITS

STOP_POINTS = 100
ROUND_TRIP_CENTS = 8
SLIP_PER_SIDE = 1


def check(vote, spread, eligible):
    """Return an audit category at the decision quote, never an order."""
    if type(spread) is not int or spread < 0:
        raise ValueError("Invalid spread in points")
    if vote.get("verdict") == "SKIP":
        reason = vote.get("reason")
        return reason if reason and reason != "RESEARCH_PASS" else "INVALID_SCORE"
    score, cutoff = vote.get("score"), vote.get("cutoff")
    if (
        vote.get("verdict") != "PASS"
        or vote.get("reason") != "ABOVE_CUTOFF"
        or "error" in vote
        or any(type(x) not in (float, int) or not math.isfinite(x) for x in (score, cutoff))
        or score < cutoff
    ):
        return "INVALID_SCORE"
    if score <= 0:
        return "NO_NET_MARGIN"
    # In these four 0.01 lot books each price point equals one USD cent.
    if spread + 2 * SLIP_PER_SIDE + ROUND_TRIP_CENTS > STOP_POINTS * LIMITS["max_cost_r"]:
        return "PAPER_COST"
    return "RESEARCH_PASS" if eligible is True else "INELIGIBLE_MODEL"


def evaluate(model, prefix, facts, *, run_end=None):
    """Score an archived decision with its own restored model and quote contract.

    Supply the matching run.json inclusive UTC end date for out-of-sample attribution.
    Unknown or overlapping dates retain the raw vote without eligibility.
    Never use this diagnostic as a reviewer vote.
    """
    from scripts import ai_comparison_models, boosting

    if (
        facts["symbol"] not in ("AUDUSD", "EURUSD", "GBPUSD", "NZDUSD")
        or facts.get("side") not in ("BUY", "SELL")
        or facts["stop_points"] != STOP_POINTS
        or facts["target_points"] != 3 * STOP_POINTS
        or any(type(facts[k]) is not int for k in ("bid", "ask", "spread", "quote_ms", "close_ms"))
        or facts["close_ms"] < 0
        or facts["close_ms"] % 60_000
        or facts["bid"] <= 0
        or facts["ask"] < facts["bid"]
        or facts["spread"] != facts["ask"] - facts["bid"]
        or not facts["close_ms"] <= facts["quote_ms"] < facts["close_ms"] + 60_000
    ):
        raise ValueError("Unexpected FX paper contract")
    earlier = False
    if run_end is not None:
        if type(run_end) is not str or date.fromisoformat(run_end).isoformat() != run_end:
            raise ValueError("Noncanonical run end")
        earlier = (date.fromisoformat(run_end) - date(1970, 1, 1)).days < facts["close_ms"] // 86_400_000
    meta = model["meta"]
    holdout = meta["holdout"]
    if meta["model_format"] != boosting.FORMAT or meta["entry"]["kind"] != "ranking":
        raise ValueError("Requires a restored Forex ranking model")
    if set(prefix) != set(ai_comparison_models.forward.GROUPS["Forex"]) or any(
        len(times) == 0 or not (times[:-1] < times[1:]).all() or times[-1] >= facts["close_ms"] // 60_000
        for times, _ in prefix.values()
    ):
        raise ValueError("Incomplete or forward-looking history")
    vote = ai_comparison_models.score(model, prefix, facts)
    if vote.get("cutoff") != holdout["cutoff"]:
        raise ValueError("Mismatched model threshold")
    eligible = earlier and holdout.get("eligible") is True and holdout.get("sufficient") is True
    return dict(
        model_sha256=meta["model_sha256"],
        run_end=run_end,
        out_of_sample=earlier,
        model_eligible=eligible,
        raw=vote,
        paper_cost_points=facts["spread"] + 2 * SLIP_PER_SIDE + ROUND_TRIP_CENTS,
        category=check(vote, facts["spread"], eligible),
        diagnostic_only=True,
        order_authority=False,
    )
