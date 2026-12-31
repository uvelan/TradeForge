"""Pinned post-seal arithmetic fixture. Never reads provider data or account state.

One synthetic acquisition per complete unit, no recycling of intraperiod
proceeds. A synthetic credit is confirmed at the next unit boundary. An open
position blocks all later entries and marks. Attribution rewinds the starting
balance independently for every parent. Neither is investment evidence.
"""

from bisect import bisect_right

from .study_contract import Checks, Outcome, digest
from .study_stats import paired, qualify

JOB = digest("india33-synthetic-rehearsal-v3/one-slot/costs/unknown-lock")
OPENING = 100_000


def _check(condition):
    if not condition:
        raise ValueError("Inconsistent synthetic outcome bundle")


def _evidence(panel):
    """Only called by the fixed rehearsal job after SPENT."""
    result = []
    for ordinal, parent in enumerate(panel.parents):
        key = digest([panel.plan.horizon, parent])
        seed = int(digest([JOB, key, panel.plan.seed])[:12], 16)
        # This deterministic fault schedule is part of the frozen job.
        missing = ordinal % 53 == 48 or parent.end_ms <= parent.start_ms
        result.append(
            {
                "parent": key,
                "ask": 28000 + seed % 26000,
                "spread": 3 + seed % 9,
                "bid_move": (seed // 17) % 1401 - 700,
                "fill": ordinal % 7 != 2,
                "unpriced": missing,
                "venue": parent.routes[0][0],
            }
        )
    return result


def _outcome(parent, quote, arm, cash):
    if arm == "no-action":
        return Outcome("abstain"), 0, 0
    if not quote["fill"]:
        return Outcome("no-fill", evidence_digest=digest(quote)), 0, 0
    if cash is None or cash < quote["ask"] + 200:
        return Outcome("blocked"), 0, 0
    entry = quote["ask"]
    fee = (entry * 5 + 9999) // 10000
    if quote["unpriced"]:
        return Outcome("open", fees_bp=fee * 10000 / cash, evidence_digest=digest(quote)), entry, fee
    exit_price = entry + quote["bid_move"] - quote["spread"]
    fee += (exit_price * 5 + 9999) // 10000
    gross = exit_price - entry
    return (
        Outcome(
            "priced",
            gross * 10000 / cash,
            fee * 10000 / cash,
            evidence_digest=digest(quote),
            exit_ms=parent.end_ms,
            available_ms=parent.end_ms,
        ),
        entry,
        fee,
    )


def _account(panel, evidence, arm, control):
    cash = OPENING
    records, path = [], []
    paid = turnover = losses = drawdown = 0
    peak = OPENING
    last_exit = None
    starts = [a for a, _ in panel.units]
    buckets = [[] for _ in starts]
    for i, parent in enumerate(panel.parents):
        unit = bisect_right(starts, parent.decision_ms) - 1
        _check(unit >= 0 and parent.decision_ms <= panel.units[unit][1])
        buckets[unit].append(i)
    for unit, group in enumerate(buckets):
        opening = cash
        occupied = False
        for i in group:
            quote, parent = evidence[i], panel.parents[i]
            # Synthetic challengers differ only by a fixed spread screen.
            abstain = arm not in (control, "no-action") and quote["spread"] > 9
            cap = min(OPENING - max(losses, drawdown), 5000 if panel.plan.horizon == "ownership" else OPENING)
            blocked = quote["ask"] + 200 > cap or (last_exit is not None and parent.decision_ms < last_exit + 60000)
            if arm == "no-action":
                outcome, debit, fee = Outcome("abstain"), 0, 0
            elif cash is None or occupied or blocked:
                outcome, debit, fee = Outcome("blocked"), 0, 0
            elif abstain:
                outcome, debit, fee = Outcome("abstain"), 0, 0
            else:
                outcome, debit, fee = _outcome(parent, quote, arm, cash)
            if debit:
                occupied = True
                paid += fee
                turnover += debit
                if outcome.status == "open" or parent.end_ms > panel.units[unit][1]:
                    cash = None
                else:
                    gain = quote["bid_move"] - quote["spread"]
                    turnover += debit + gain
                    cash += gain - fee
                    losses += max(0, fee - gain)
                    peak = max(peak, cash)
                    drawdown = max(drawdown, peak - cash)
                    last_exit = parent.end_ms
            records.append(
                {
                    "parent": quote["parent"],
                    "status": outcome.status,
                    "entry_paise": debit,
                    "fees_paise": fee,
                    "balance_paise": cash,
                }
            )
        path.append(None if cash is None else (cash - opening) * 10000 / opening)
    return path, dict(
        records=records,
        fees_paise=paid,
        turnover_paise=turnover,
        ending_paise=cash,
        opening_paise=OPENING,
        loss_paise=losses,
        drawdown_paise=drawdown,
        unresolved=cash is None,
    )


def _panel_output(panel, evidence):
    _check(len(evidence) == len(panel.parents))
    for quote, parent in zip(evidence, panel.parents, strict=True):
        _check(quote["parent"] == digest([panel.plan.horizon, parent]) and quote["venue"] == parent.routes[0][0])
        _check(type(quote["fill"]) is bool and type(quote["unpriced"]) is bool)
        _check(all(type(quote[key]) is int for key in ("ask", "spread", "bid_move")))
        _check(28000 <= quote["ask"] < 54000 and 3 <= quote["spread"] <= 11 and abs(quote["bid_move"]) <= 700)
    arms, portfolios, accounts, comparisons, judgments = {}, {}, {}, {}, {}
    baseline = panel.arms[0]
    for arm in panel.arms:
        arms[arm] = [
            Outcome("abstain") if arm != baseline and quote["spread"] > 9 else _outcome(parent, quote, arm, OPENING)[0]
            for parent, quote in zip(panel.parents, evidence, strict=True)
        ]
        portfolios[arm], accounts[arm] = _account(panel, evidence, arm, baseline)
        if arm == baseline:
            continue
        comparisons[arm] = paired(arms[baseline], arms[arm])
        # Synthetic quotes are never independent qualification evidence.
        account = accounts[arm]
        checks = Checks(
            False,
            False,
            False,
            False,
            (0, 0),
            0,
            account["fees_paise"] * 10000 / OPENING,
            account["turnover_paise"] / OPENING,
            0,
        )
        judgments[arm] = qualify(panel, portfolios[baseline], portfolios[arm], checks)
    return dict(
        denominator=len(evidence),
        opportunities=digest(panel.parents),
        arms=arms,
        attribution=comparisons,
        units=panel.units,
        portfolio=portfolios,
        accounts=accounts,
        qualification=judgments[panel.arms[1]],
        judgments=judgments,
        evidence=evidence,
        job=JOB,
        synthetic=True,
    )


def synthetic_job(family):
    _check(family.job_digest == JOB)
    return {panel.plan.horizon: _panel_output(panel, _evidence(panel)) for panel in family.panels}


def verify_output(panel, output):
    """Reconstruct the fixed synthetic job independently of all returned prices."""
    _check(digest(output) == digest(_panel_output(panel, _evidence(panel))))
