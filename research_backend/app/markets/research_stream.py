"""Historical 30-minute cash signals, independent of later fills and day quality."""

from . import research_lab as lab
from . import research_features
from .contracts import check, digest
from .research_contracts import Decision


def replay(session, *, volumes=(), after_ms=0, through_ms=None, clock="PUBLISHED"):
    """Use exchange close labels. M1 archives cannot prove real-time arrival."""
    check(clock == "PUBLISHED", "Received-time replay requires a recorded arrival stream", 409)
    stop = session["through"] if through_ms is None else through_ms
    check(type(stop) is int and type(after_ms) is int and 0 <= after_ms <= stop <= session["through"],
          "Choose an ordered partition within the available history")
    check(session["basis"] == "TRADE" and session["scale"] == 100 and not session.get("quarantined"),
          "Choose an undisputed cash trade session", 409)
    minute = lab.MINUTE
    # Partitions use (after, through] close times. The first decision still needs warmup.
    prefix = [b for b in session["bars"] if after_ms - lab.WINDOW * minute <= b[0] and b[0] + minute <= stop]
    bars = {b[0]: b for b in prefix}
    check(len(bars) == len(prefix), "Duplicate cash minutes", 409)
    source = {k: session[k] for k in ("provider", "venue", "symbol", "basis", "source", "scale")}
    results = []
    for start, end in session.get("segments", [[session["start"], session["end"]]]):
        # Reserve the same scheduled exit buffer as v1. Never index into a compressed
        # sequence of observed bars, which would move all later cutoffs after a gap.
        for at in range(start + lab.WINDOW * minute, end - (lab.HOLD + 15) * minute, lab.WINDOW * minute):
            if at > stop:
                break
            if at <= after_ms:
                continue
            window = [bars.get(t) for t in range(at - lab.WINDOW * minute, at, minute)]
            signal = None
            snapshot = None
            if None in window:
                reason = "MINUTE_GAPS"
            else:
                prior = [[day.get(b[0]) for b in window[-5:]] for day in volumes]
                snapshot = research_features.archived(session, window, at, prior)
                signal = snapshot["signal"]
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
            results.append(dict(decision.model_dump(), id=decision.fingerprint(), signal=signal,
                                features={k: v for k, v in snapshot.items() if k != "signal"} if snapshot else None))
    return results
