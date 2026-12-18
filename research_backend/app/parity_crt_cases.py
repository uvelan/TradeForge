"""Deterministic, invented bid/ask windows for the CRT adapters. Never open an archive."""
from dataclasses import dataclass
from datetime import date

from .crt_sessions import bounds
from .midnight_market import Bar, stamp


@dataclass(frozen=True)
class Window:
    """One complete study interval. Quotes are ordered UTC ms, bid and ask in 1e-5.

    The caller supplies a same-feed paired tape in the same units, or an empty
    tuple to exercise missing peer handling. Prices arrive at observation time.
    A prior daily bar, if supplied, must be complete before this FX day.
    """
    day: str
    symbol: str
    quotes: tuple[tuple[int, int, int], ...]
    peer: tuple[tuple[int, int, int], ...] = ()
    previous: Bar | None = None
    first_hour: int = 6
    require_daily: bool = False
    use_fvg: bool = True
    smt_reference: str = "hourly"


DAY = date(2026, 1, 7)
OPEN, END = bounds(DAY, "NY AM")
START = stamp(DAY, 9)
HOUR = 3600
DURATION = 4*HOUR
OFFSET = 100_000


def price(n):
    return OFFSET + 10*n


class Tape:
    """Define a quote path, then derive every resolution from those same ticks."""
    def __init__(self, start, end, level):
        self.minute = {}
        self.span(start, end-start, level, level, level, level)

    def span(self, start, duration, opening, high, low, close):
        for at in range(start, start+duration, 60):
            self.minute[at] = [(0, close)]
        self.minute[start] = [(0, opening), (100, low), (200, high), (300, close)]

    def ticks(self):
        return tuple((t*1000+dt, price(bid), price(bid)+1)
                     for t, changes in sorted(self.minute.items()) for dt, bid in changes)


def _window(primary, peer=None, **options):
    return Window(str(DAY), "EURUSD", primary.ticks(), peer.ticks() if peer else (), **options)


def parent(*, missing=False, no_fill=False, ambiguous=False, short=False):
    """H4 defense, lower low on the primary, higher low on its peer, then CISD."""
    start = START-5*DURATION
    primary = Tape(start, START+DURATION, 120)
    peer = Tape(start, START+DURATION, 120)
    for i, values in enumerate([(110,120,104,106), (106,110,100,104),
                                (104,111,102,108), (108,155,99,106)]):
        primary.span(start+i*DURATION, DURATION, *values)
    for i in range(16):
        at = START-DURATION+i*900
        low = {2:100, 8:97}.get(i,103)
        primary.span(at, 900, 106, 110, low, 106)
        peer.span(at, 900, 120, 130, {2:100, 8:105}.get(i,115), 120)
    primary.span(START-900, 900, 105, 106, 100, 101)
    if ambiguous:
        primary.span(START-DURATION, 900, 106, 156, 103, 106)
    primary.span(START, 900, 101, 115, 100, 112)
    primary.span(START+900, 180, 112, 113, 108, 109)
    primary.span(START+1080, 180, 109, 119, 109, 118)
    primary.span(START+1260, 180, 118, 121, 115, 119)
    primary.span(START+1440, 360, 119, 121, 114, 119)
    if not no_fill:
        primary.minute[START+1800] = [(0,104), (1,107), (2,104), (3,156)]
    if short:
        for tape in (primary, peer):
            for at, events in tape.minute.items():
                tape.minute[at] = [(delay, 240-bid) for delay, bid in events]
    return _window(primary, None if missing else peer)


def session():
    start, end = bounds(DAY, "SB AM")
    tape = Tape(start-4500, end, 110)
    for t in range(start-4500, start-60, 60):
        tape.span(t, 60, 110, 130, 100, 110)
    tape.span(start-60, 60, 109, 110, 95, 102)
    tape.span(start, 60, 102, 122, 101, 121)
    tape.span(start+60, 60, 121, 125, 116, 120)
    tape.minute[start+120] = [(0,115), (1,115), (2,130)]
    return _window(tape)


def new_york(*, phase7=False, missing=False, conflict=False, no_fill=False, **options):
    day_start = OPEN-14*HOUR
    primary, peer = (Tape(day_start, day_start+86400, 135) for _ in range(2))
    for tape in (primary, peer):
        for i in range(14):
            tape.span(day_start+i*HOUR, HOUR, 125, 145, 90, 125)
        tape.span(day_start+9*HOUR, HOUR, 125, 150, 80, 125)
        tape.span(day_start+11*HOUR, HOUR, 125, 135, 95, 125)
        if phase7:
            for i in range(-12, 12):
                tape.span(OPEN+i*300, 300, 112, 115, 110, 112)
            tape.span(OPEN-1800, 300, 112, 150, 110, 112)
            tape.span(OPEN-900, 300, 112, 120, 110, 112)
            tape.span(OPEN, 300, 112, 113, 100 if tape is primary else 70, 105)
            tape.span(OPEN+300, 300, 105, 129, 104, 125)
            tape.span(OPEN+600, 3000, 125, 128, 122, 125)
        else:
            for i in range(-24, 0):
                tape.span(OPEN+i*300, 300, 125, 140, 115, 135)
            tape.span(OPEN-6300, 300, 125, 150, 110, 125)
            tape.span(OPEN-3000, 300, 125, 140, 100 if tape is primary else 85, 135)
    if phase7:
        primary.minute[OPEN+HOUR] = [(0,119), (1,119), (2,163)]
    else:
        primary.span(OPEN, END-OPEN, 151, 152, 151, 152)
        primary.minute[OPEN] = [(1,151), (1,98 if conflict else 149), (2,152 if no_fill else 149), (3,152)]
        if not no_fill:
            primary.minute[OPEN+300] = [(0,149), (1,149), (2,253)]
    previous = Bar(day_start-86400, price(120), price(185), price(85), price(120), 1)
    return _window(primary, None if missing else peer, previous=previous, **options)
