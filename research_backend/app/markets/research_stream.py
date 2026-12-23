"""Historical 30-minute cash signals, independent of later fills and day quality."""

from . import research_lab as lab
from .contracts import check, digest
from .research_contracts import Decision


def replay(session):
    """Use exchange close labels. M1 archives cannot prove real-time arrival."""
    check(session["basis"] == "TRADE" and session["scale"] == 100 and not session.get("quarantined"),
          "Choose an undisputed cash trade session", 409)
    minute = lab.MINUTE
    bars = {b[0]: b for b in session["bars"]}
    check(len(bars) == len(session["bars"]), "Duplicate cash minutes", 409)
    source = {k: session[k] for k in ("provider", "venue", "symbol", "basis", "source", "scale")}
    results = []
    for start, end in session.get("segments", [[session["start"], session["end"]]]):
        # Reserve the same scheduled exit buffer as v1. Never index into a compressed
        # sequence of observed bars, which would move all later cutoffs after a gap.
        for at in range(start + lab.WINDOW * minute, end - (lab.HOLD + 15) * minute, lab.WINDOW * minute):
            if at > session["through"]:
                break
            window = [bars.get(t) for t in range(at - lab.WINDOW * minute, at, minute)]
            signal = None
            if None in window:
                reason = "MINUTE_GAPS"
            else:
                signal = lab.features(window, lab.WINDOW)
                if not signal["side"]:
                    reason = "INSIDE_RANGE"
                elif (signal["volume_ratio"] or 0) < 1.2:
                    reason = "WEAK_VOLUME"
                elif signal["capacity"] < 1:
                    reason = "PARTICIPATION_LIMIT"
                else:
                    reason = None
            decision = Decision(
                venue=session["venue"], symbol=session["symbol"], clock="PUBLISHED",
                definition="cash-range-signal-v2", available_ms=at, cutoff_ms=at,
                provider_revision=digest([source, window]), feature_digest=digest(signal),
                side=signal["side"] if signal else None, reason=reason,
            )
            results.append(dict(decision.model_dump(), id=decision.fingerprint(), signal=signal))
    return results
