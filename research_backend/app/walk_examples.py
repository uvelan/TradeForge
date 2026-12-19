"""Fixed, synthetic MOVE-overlay lessons. No stored observations or authority."""
from datetime import datetime, timedelta

from . import walk_forward
from .markets.contracts import digest

CASES = ("PASS", "STRESS", "DRIFT", "REPEATED", "LATE", "UNKNOWN")
_START = datetime.fromisoformat("2025-05-05T10:00:00+05:30")
AS_OF_MS = int(datetime.fromisoformat("2025-06-30T10:00:00+05:30").timestamp())*1000

# Synthetic bid moves are known before the outcome. Apply the cash MOVE
# threshold of three ticks to the same four opportunities in each session.
# A skipped opportunity can win. A retained trade can lose.
_MOVE_TICKS = (5, 4, 2, 6)
_BASELINE_BPS = (
    (7500, -3500, -2400, 3800),
    (-4200, 6000, -3400, 4200),
    (4000, 8000, 600, -2800),
    (9600, -3100, -6000, 1000),
    (11000, -4500, -2800, 2400),
    (5300, 8100, -2400, -1800),
    (6000, -8000, -10000, 6100),
    (8500, 3200, 1200, -4600),
)


def sample():
    """Forty invented NSE weekdays with four distinct half-hour opportunities each."""
    rows = []
    for day in range(40):
        session = _START + timedelta(days=day + 2*(day//5))
        for slot in range(4):
            close = int((session+timedelta(minutes=30*slot)).timestamp())*1000
            decision = close + 3000
            index = (slot+day)%4
            traded = _MOVE_TICKS[index] >= 3
            baseline = _BASELINE_BPS[day % len(_BASELINE_BPS)][index]
            rows.append(dict(parent=digest(["SYNTHETIC_MOVE_V1","NSE",close]),
                             session="NSE:"+session.date().isoformat(), known_ms=decision-100,
                             decision_ms=decision, deadline_ms=decision+330000,
                             recorded_ms=decision+331000, shadow=True, ledger_ok=True,
                             baseline_bps=baseline, net_bps=baseline if traded else 0,
                             traded=traded, cost_bps=100))
    return rows


def build(case: str):
    """Run the actual frozen validation gates on one named teaching case."""
    if type(case) is not str or case not in CASES:
        raise ValueError("Unknown walk-forward example")
    rows = sample()
    if case == "STRESS":
        for row in rows:
            row["cost_bps"] = 1200
    elif case == "DRIFT":
        # The challenger still avoids losses, but the missed baseline
        # outcomes are smaller in the final eight sessions alone.
        for row in rows[-32:]:
            if not row["traded"]:
                row["baseline_bps"] //= 3
    elif case == "REPEATED":
        rows[-1]["parent"] = rows[0]["parent"]
    elif case == "LATE":
        rows[-1]["known_ms"] = rows[-1]["decision_ms"]+1
    elif case == "UNKNOWN":
        rows[-2].update(net_bps=None, baseline_bps=None, traded=False)
    report = walk_forward.validate(rows,as_of_ms=AS_OF_MS)
    key = digest(["SYNTHETIC",case,rows,walk_forward.policy(),report])
    return dict(mode="SYNTHETIC",order_authority=False,promotion_authority=False,report=report,digest=key)
