from .. import COMMON, detect

CHECKS = COMMON | {
    "A10": ("bid ask level", lambda bid, ask, level: bid > ask or bid <= level < ask),
    "A11": (
        "session_open unique_hour rollover",
        lambda session_open, unique_hour, rollover: session_open != 1 or unique_hour != 1 or rollover != 0,
    ),
    "A12": ("age max_age oriented", lambda age, max_age, oriented: age > max_age or oriented != 1),
    "A13": (
        "forecast_received actual_received decision",
        lambda forecast_received, actual_received, decision: not forecast_received < actual_received <= decision,
    ),
}


def assess(snapshot, case, sample):
    return detect(snapshot, case, sample, venues=("FX",), checks=CHECKS)
