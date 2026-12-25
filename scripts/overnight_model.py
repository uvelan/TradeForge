"""Small chronological benchmark fitted only to completed baseline episodes.

The training cut and unmodified coefficients travel in the session checkpoint.
No file deserialization of executable estimators and no fitting in the quote loop.
"""
from math import exp, isfinite

FEATURES = ("width", "cost", "impulse", "follow_through")
MINIMUM = 40


def features(facts):
    sign = {"BUY": 1, "SELL": -1}[facts["side"]]
    _, mid, last = facts["bars"]
    width = facts["high"] - facts["low"]
    values = (width, facts["spread"], sign * (mid["close"] - mid["open"]),
              sign * (last["close"] - last["open"]))
    if any(type(x) is not int for x in values) or width <= 0 or values[1] < 0:
        raise ValueError("Invalid setup")
    return [1.0] + [max(-5., min(5., x / 50)) for x in values]


def availability(book):
    return {(a["data"]["reservation"], a["data"]["fill_id"]): a["at"] for a in book["actions"]
            if a["action"] == "FILL" and a["result"]["status"] == "CLOSED"}


def examples(session):
    """Join by reservation and recorded setup ID, never by nearest timestamp."""
    if (session["status"] != "STOPPED" or session.get("reconciled") is not True
            or session["diagnostic_only"] is not True or session["order_authority"] is not False):
        raise ValueError("Expected an audited, closed session")
    book = session["books"]["A"]
    signals = {a["result"]["reservation"]: a for a in book["actions"]
               if a["action"] == "RESERVE" and a["result"]["status"] == "RESERVED"}
    receipts = availability(book)
    for episode in book["state"]["episodes"]:
        received = receipts[episode["reservation"], episode["final_fill"]]
        action = signals[episode["reservation"]]
        ref = action["setup_id"]
        review = session["reviews"][ref]
        if not (session["started_ms"] <= review["at"] <= action["at"] <= episode["closed_ms"]
                <= received <= session["updated_ms"]):
            raise ValueError("Outcome timing mismatch")
        yield dict(ref=ref, at=review["at"], closed_ms=received,
                   facts=review["facts"], net=episode["native_net"])


def probability(coef, row):
    score = sum(w*x for w, x in zip(coef, row, strict=True))
    return 1 / (1 + exp(-max(-50., min(50., score))))


def fit(rows, cutoff_ms):
    """Purged 80/20 split. The last fifth is evaluated once and never optimized."""
    ordered = sorted((r for r in rows if r["closed_ms"] < cutoff_ms), key=lambda r: (r["at"], r["ref"]))
    if len({r["ref"] for r in ordered}) != len(ordered):
        raise ValueError("Duplicate setup")
    if any(type(r["net"]) is not int or type(r["at"]) is not int or type(r["closed_ms"]) is not int
           or not 0 <= r["at"] <= r["closed_ms"] for r in ordered):
        raise ValueError("Invalid training row")
    model = dict(cutoff_ms=cutoff_ms, count=len(ordered), status="INSUFFICIENT_HISTORY")
    if len(ordered) < MINIMUM:
        return model
    boundary = ordered[len(ordered)*4//5]["at"]
    train = [(features(r["facts"]), int(r["net"] > 0)) for r in ordered if r["closed_ms"] < boundary]
    valid = [r for r in ordered if r["at"] >= boundary]
    if len(train) < 24 or len({y for _, y in train}) < 2:
        return model
    coef = [0.] * (len(FEATURES)+1)
    for _ in range(60):
        gradient = [0.] * len(coef)
        for x, y in train:
            residual = probability(coef, x) - y
            for i, val in enumerate(x):
                gradient[i] += residual * val
        coef = [w - .04 * (g / len(train) + .01 * w) for w, g in zip(coef, gradient)]
    accepted = [r for r in valid if probability(coef, features(r["facts"])) >= .5]
    return dict(model, status="FITTED", coef=coef, train=len(train), validation=len(valid),
                boundary_ms=boundary, accepted=len(accepted), validation_net=sum(r["net"] for r in accepted))


def vote(model, review, at):
    def result(verdict, reason, detail, **extra):
        return dict(verdict=verdict, reason=reason, detail=detail, finished_ms=at, latency_ms=0, **extra)
    try:
        if not review["facts"]["close_ms"] <= review["at"] <= at < review["facts"]["close_ms"] + 60000:
            return result("SKIP", "EXPIRED", "No timely model result.")
        if model["status"] != "FITTED" or model["cutoff_ms"] > review["at"]:
            raise ValueError("Unavailable model")
        if not all(type(w) in (int, float) and isfinite(w) and abs(w) <= 100 for w in model["coef"]):
            raise ValueError("Invalid coefficients")
        p = probability(model["coef"], features(review["facts"]))
        return result("PASS" if p >= .5 else "SKIP", "QUANT_PASS" if p >= .5 else "QUANT_BELOW",
                      f"Baseline outcome probability {p:.3f} against 0.500.", score=p)
    except (ValueError, KeyError, TypeError, OverflowError):
        return result("SKIP", "UNAVAILABLE", "No valid prior fit for this setup.", error="UNAVAILABLE")
