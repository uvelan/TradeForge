from .. import COMMON, detect

CHECKS = COMMON | {
    "A01": ("confirmed continuous", lambda confirmed, continuous: confirmed != 1 or continuous != 1),
    "A02": (
        "breakout relative_volume_ppm sector_confirmed edge cost",
        lambda breakout, relative_volume_ppm, sector_confirmed, edge, cost: (
            breakout != 0 and (relative_volume_ppm < 1500000 or sector_confirmed != 1 or edge <= cost)
        ),
    ),
    "A04": (
        "depth_changes executed refreshed",
        lambda depth_changes, executed, refreshed: depth_changes > executed + refreshed,
    ),
    "A05": ("copies origins verified", lambda copies, origins, verified: copies > origins or verified != 1),
    "A06": ("held locked executable", lambda held, locked, executable: held > 0 and (locked != 0 or executable != 1)),
    "A07": ("delivery_ready scan", lambda delivery_ready, scan: delivery_ready > scan),
    "A08": (
        "same_units recurring same_period amended",
        lambda same_units, recurring, same_period, amended: (
            same_units != 1 or recurring != 1 or same_period != 1 or amended != 0
        ),
    ),
    "A09": (
        "before after numerator denominator",
        lambda before, after, numerator, denominator: (
            not numerator or not denominator or (before != after and before * denominator == after * numerator)
        ),
    ),
}


def assess(snapshot, case, sample):
    return detect(snapshot, case, sample, venues=("NSE", "BSE"), checks=CHECKS)
