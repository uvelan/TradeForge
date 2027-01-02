"""Rebuild the strict FX selection ledger from frozen, pre-lock scenario outcomes."""

from datetime import date

from scripts import fx_retest_learning as fx
from scripts.execution_learning import FX_STRICT, Event
from scripts.fx_gross_study import choices

_DELAYS = (250, 500, 1000)


def _start(row):
    day = date.fromisoformat(row["day"])
    return (day - date(1970, 1, 1)).days * 86_400_000 + row["minute"] * 60_000


def verify_setup(row):
    """Apply the original quote and gap guards to the recorded decision."""
    values = row["features"][:-2]
    x = dict(zip(fx.FEATURES, values, strict=True))
    minute = row["minute"]
    if (
        type(minute) is not int
        or x["minute"] != minute
        or type(row["at"]) is not int
        or not 0 <= row["at"] - _start(row) <= 10_000
        or x["direction"] not in (-1, 1)
        or x["gap"] <= 0
        or x["gap"] != int(x["gap"])
        or x["spread"] > x["gap"]
        or x["distance"] != int(x["distance"])
        or x["distance"] < -x["gap"]
        or not fx.eligible(row["symbol"], minute, x["spread"], x["atr"])
        or "resume" not in choices(values, True)
    ):
        raise ValueError("Invalid FX setup")


def _candidate(row, delay):
    if set(row["scenarios"]) != {str(d) for d in _DELAYS}:
        raise ValueError("Incomplete FX scenarios")
    outcome = row["scenarios"][str(delay)]
    end, net = outcome["end"], outcome["net"]
    start = _start(row)
    earliest = row["at"] + 100 + delay
    # A cancellation consumes an attempt at its release time. No reservation consumes none.
    if end is None:
        valid = net is None
    elif type(end) is not int:
        valid = False
    elif net is None:
        valid = earliest <= end < start + 70_000
    else:
        valid = type(net) is int and earliest < end < start + (1245 - row["minute"]) * 60_000
    if not valid:
        raise ValueError("Invalid FX outcome")
    return Event(row["day"], row["symbol"], row["minute"], (), True, net, end, row["at"], FX_STRICT)


def _key(row):
    return row["day"], row["symbol"], row["minute"]


def verify_replay(result, delay, arm, book, trades):
    """Compare attempts, exact fill identities and realized prices after all portfolio locks."""
    if type(delay) is not int or delay not in _DELAYS or arm not in ("reference", "filtered", "model"):
        raise ValueError("Unknown FX simulation")
    rows, mask = [], []
    for r in result["decisions"]:
        rows.append(_candidate(r, delay))
        mask.append(
            arm == "reference" or (arm == "filtered" and r["reason"] != "structure") or r["reason"] == "selected"
        )
    attempts, fills = fx.book(rows, mask)
    expected = {_key(t): (t["exit"], t["net"]) for t in fills}
    actual = {_key(t): (t["exit"], t["net"]) for t in trades}
    if book["attempts"] != attempts or len(actual) != len(trades) or actual != expected:
        raise ValueError("Changed FX attempts or fills")
    first_tick = {_key(r): r["at"] for r in result["decisions"]}
    if any(t["opened"] < first_tick[_key(t)] + 100 + delay for t in trades):
        raise ValueError("FX entry before decision latency")
