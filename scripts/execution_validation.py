"""Apply frozen models to disjoint periods. All reports are diagnostic only."""

import numpy as np

from scripts import execution_learning as ml


def outcomes(rows, mask, forex):
    values = [r.net for r, chosen in zip(rows, mask, strict=True) if chosen]
    priced = [x for x in values if x is not None]
    return dict(
        signals=len(values),
        priced=len(priced),
        mean_fill=float(np.mean(priced)) if priced else None,
        mean_setup=sum(priced) / len(values) if forex and values else None,
    )


def summary(trades, reference):
    def index(items):
        lookup = {(t["day"], t["minute"], t["symbol"]): t["net"] for t in items}
        if len(lookup) != len(items):
            raise ValueError("Duplicate fill")
        return lookup

    after, before = index(trades), index(reference)
    if any(before[k] != after[k] for k in before.keys() & after.keys()):
        raise ValueError("Mismatched execution on shared fills")
    equity = peak = dd = 0
    amounts = {}
    for t in trades:
        key = t["day"], t["exit"]
        amounts[key] = amounts.get(key, 0) + t["net"]
    for key in sorted(amounts):
        equity += amounts[key]
        peak = max(peak, equity)
        dd = max(dd, peak - equity)
    removed = before.keys() - after.keys()
    added = after.keys() - before.keys()
    return dict(
        fills=len(trades),
        wins=sum(n > 0 for n in after.values()),
        net=equity,
        drawdown=dd,
        removed=len(removed),
        removed_net=sum(before[k] for k in removed),
        added=len(added),
        added_net=sum(after[k] for k in added),
    )


def compare(folder, venue, rows, names, tape=None, slip=2):
    import json

    from scripts import fx_retest_learning, india_signal_quality

    fx = venue == "FX"
    raw, take = ml.predict(folder, venue, rows, names)
    if not fx and slip != 2:
        from dataclasses import replace

        from scripts.india_execution_study import timer_label

        # Freeze the predictions before revaluing opportunity outcomes.
        stressed = []
        for row in rows:
            value = timer_label(venue, tape[row.day, row.symbol], row.minute, slip)
            stressed.append(replace(row, net=None if np.isnan(value) else value))
        rows = stressed
    hurdle = json.loads((folder / "manifest.json").read_bytes())["p99"]
    masks = dict(reference=np.ones(len(rows), bool), screen=np.array([r.quality for r in rows]), model=take)
    out = dict(
        venue=venue,
        quote_policy=ml.policy(venue, rows),
        diagnostic_only=True,
        order_authority=False,
        first=min(r.day for r in rows),
        last=max(r.day for r in rows),
        dates=len(set(r.day for r in rows)),
        signals=len(rows),
        positive=int((raw > 0).sum()),
        best_score=float(raw.max()),
        ranked=outcomes(rows, raw >= hurdle, fx),
        books={},
    )
    fills = {}
    for arm, mask in masks.items():
        if fx:
            attempts, trades = fx_retest_learning.book(rows, mask)
            extra = dict(attempts=attempts)
        else:
            ledger = india_signal_quality.book(venue, rows, mask, tape, slip)
            trades = ledger["trades"]
            extra = {k: ledger[k] for k in ("peak", "losses", "unresolved", "fees", "blocked")}
        fills[arm] = trades
        out["books"][arm] = dict(**summary(trades, fills["reference"]), **extra, **outcomes(rows, mask, fx))
    return out, fills
