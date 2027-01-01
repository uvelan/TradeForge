"""Matched historical subset only. Never used to route orders."""

import numpy as np

from scripts.india_signal_quality import book


def veto_only(venue, rows, tape, slip=2):
    """Never replace a vetoed entry. The shadow account consumes the original slots.

    Each slot is decided before looking at a later signal. Book.session only
    needs the exit timestamp until the position has closed, and cannot open
    a second position before then. Refuse an unresolved reference rather than
    conditioning selection on a future price being available.
    """
    shadow = book(venue, rows, np.ones(len(rows), dtype=bool), tape, slip)
    if shadow["unresolved"] is not None:
        raise ValueError("Unsettled reference")
    accepted = {(r.day, r.minute, r.symbol) for r in rows if r.quality}
    retained = [t for t in shadow["trades"] if (t["day"], t["minute"], t["symbol"]) in accepted]
    # Same shadow commitment, cooldown, win lock and daily operation count.
    # A subset cannot exceed the shadow's cumulative losses or position count.
    return retained
