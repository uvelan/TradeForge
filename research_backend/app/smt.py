"""Causal SMT detection on two independently confirmed pivot streams."""

from bisect import bisect_left, bisect_right
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import NamedTuple

from .indicator_coverage import DAY, METAQUOTES_EURUSD_CLOSURES

from .indicators import Bar, swing_points
from .market import is_forex_pair, symbol_currencies


# Additional full weekday closures observed on both broker D1 histories since 1993.
_EPOCH = date(1970, 1, 1)
_PAIR_CLOSED_DAYS = {(d - _EPOCH).days for d in (
    *METAQUOTES_EURUSD_CLOSURES,
    *(date(y, 1, 1) for y in (1996, 1997, 1998, 1999, 2008, 2009, 2010, 2015, 2016, 2018, 2019, 2020, 2021, 2024)),
    *(date(y, 12, 25) for y in (2006, 2007, 2008, 2009, 2012, 2013, 2014, 2015, 2017, 2018, 2019, 2020)),
)}


def mt5_weekend_closed(stamp):
    # Native MT5 bar timestamps use the broker's calendar date. Epoch day zero was Thursday.
    return (stamp // DAY + 3) % 7 >= 5


def mt5_daily_closed(stamp):
    return mt5_weekend_closed(stamp) or stamp // DAY in _PAIR_CLOSED_DAYS


def forex_daily_closed(stamp):
    # Gregorian weekdays and month/day repeat every 400 years.
    day = _EPOCH + timedelta(days=(stamp // DAY) % 146097)
    return day.weekday() >= 5 or (day.month, day.day) in {(12, 25), (1, 1)}


def daily_pair_inputs(primary, comparison, closed):
    """A one-leg Christmas or New Year print supplies no paired observation."""
    if closed not in (mt5_daily_closed, forex_daily_closed):
        return primary, comparison, closed
    left = {bar.time for bar in primary}
    right = {bar.time for bar in comparison}
    skipped = set()
    for stamp in left ^ right:
        day = _EPOCH + timedelta(days=(stamp // DAY) % 146097)
        if (day.month, day.day) in {(12, 25), (1, 1)}:
            skipped.add(stamp)
    if not skipped:
        return primary, comparison, closed
    return ([bar for bar in primary if bar.time not in skipped],
            [bar for bar in comparison if bar.time not in skipped],
            lambda stamp: stamp in skipped or closed(stamp))


def paired_runs(left, right, step, closed=None):
    """Split paired observations at a missing leg or an unobserved trading slot."""
    run = []
    for t in sorted(left.keys() | right.keys()):
        paired = t in left and t in right
        if run:
            prev = run[-1]
            continuous = t - prev == step or (closed and (t - prev) % step == 0
                                              and all(closed(slot) for slot in range(prev + step, t, step)))
            if not paired or not continuous:
                yield run
                run = []
        if paired:
            run.append(t)
    if run:
        yield run


@dataclass(frozen=True)
class Pivot:
    time: int
    price: float
    confirmed_at: int


def confirmation_timing(event: dict, rules: dict) -> dict:
    """Explain the recorded timing, including for older immutable journal rows."""
    latest_pivot = max(event[side][point]["confirmed_at"]
                       for side in ("primary", "comparison") for point in ("previous", "current"))
    matching_closed = event["transitions"][0]["time"]
    confirmed_at = event["confirmed_at"]
    return {
        "pivot_right_bars": rules["period"],
        "all_pivots_confirmed_at": latest_pivot,
        "alignment_window_bars": rules["alignment_bars"],
        "matching_closed_at": matching_closed,
        "matching_wait_seconds": matching_closed - latest_pivot,
        "required_shared_confirmation_bars": rules["confirmation_bars"],
        "confirmation_wait_seconds": None if confirmed_at is None else confirmed_at - matching_closed,
        "reason": "Confirm all four pivots, close the UTC matching window, then wait for the configured shared closed bars.",
    }


def pivots(bars, values, period, step, paired_calendar=False):
    result = []
    for index, price in enumerate(values):
        if price is None:
            continue
        start = index - 2 * period
        if paired_calendar or all(bars[i].time - bars[i - 1].time == step for i in range(start + 1, index + 1)):
            result.append(Pivot(bars[index - period].time, price, bars[index].time + step))
    return result


def signed_change(price, reference, sign):
    return sign * (price - reference) / reference * 10_000


def crosses_level(bar, reference, sign, tolerance):
    wick = bar.high if sign == 1 else bar.low
    return signed_change(wick, reference, sign) > tolerance


def crossed_before_pivot(bars, previous, current, sign, tolerance):
    """Test only candles strictly between this instrument's two pivot candles."""
    index = bisect_right(bars, previous.time, key=lambda bar: bar.time)
    while index < len(bars) and bars[index].time < current.time:
        if crosses_level(bars[index], previous.price, sign, tolerance):
            return True
        index += 1
    return False


class AutoRelationship(NamedTuple):
    value: str
    reason: str


def automatic_relationship(primary, comparison):
    fallback = AutoRelationship("POSITIVE", "Currency details are unavailable for this comparison.")
    if not primary or not comparison:
        return fallback
    feeds = (primary, comparison)
    if not all(feed["source"] in {"MT5", "MT5_SAVED"} for feed in feeds):
        # Preserve the chart's original default for other data sources.
        symbols = {feed["symbol"].upper().split(".", 1)[0] for feed in feeds}
        value = "INVERSE" if symbols == {"EURUSD", "USDJPY"} else "POSITIVE"
        return AutoRelationship(value, "Using the default for this data source.")

    currencies = []
    for feed in feeds:
        # Saved partitions predate contract metadata and are identified by symbol.
        pair = None
        if feed["source"] == "MT5":
            if feed.get("is_forex") is False:
                return fallback
            pair = feed.get("forex_currencies")
        base_quote = pair or symbol_currencies(feed["symbol"])
        if not base_quote or not is_forex_pair(*base_quote):
            return fallback
        currencies.append(base_quote)
    roles = ("base", "quote")
    for index, currency in enumerate(currencies[0]):
        if currency in currencies[1]:
            peer_index = currencies[1].index(currency)
            value = "POSITIVE" if index == peer_index else "INVERSE"
            reason = f"{currency} is the {roles[index]} currency in {primary['symbol']} and the {roles[peer_index]} currency in {comparison['symbol']}."
            return AutoRelationship(value, reason)
    return AutoRelationship("POSITIVE", "The pairs have no shared currency.")


def default_relationship(primary, comparison):
    return automatic_relationship(primary, comparison).value


def comparison_swing(primary_label, relationship):
    if relationship == "INVERSE":
        return "Swing low" if primary_label == "Swing high" else "Swing high"
    return primary_label


def divergence_leader(primary, comparison, tolerance):
    if primary > tolerance and comparison < -tolerance:
        return "primary"
    if comparison > tolerance and primary < -tolerance:
        return "comparison"
    return None


def nearest_peer(times, target, window, next_peer):
    lo = bisect_left(times, target - window, lo=next_peer)
    hi = bisect_right(times, target + window, lo=lo)
    if lo < hi:
        return min(range(lo, hi), key=lambda index: (abs(times[index] - target), times[index]))
    return None


def detect_smt(primary: list[Bar], comparison: list[Bar], period: int, step: int, *,
               alignment_bars: int = 2, tolerance_bps: float = 0.5, confirmation_bars: int = 1,
               closed=None, relationship="POSITIVE") -> list[dict]:
    if closed:
        primary, comparison, closed = daily_pair_inputs(primary, comparison, closed)
        left, right = ({bar.time: bar for bar in lane} for lane in (primary, comparison))
        events = []
        for run in paired_runs(left, right, step, closed):
            events.extend(detect_segment([left[t] for t in run], [right[t] for t in run],
                                         period, step, alignment_bars, tolerance_bps, confirmation_bars, True, relationship))
        return events
    return detect_segment(primary, comparison, period, step, alignment_bars, tolerance_bps, confirmation_bars, False, relationship)


def detect_segment(primary, comparison, period, step, alignment_bars, tolerance_bps, confirmation_bars, paired_calendar, relationship):
    if not primary or not comparison:
        return []
    left = {bar.time: bar for bar in primary}
    right = {bar.time: bar for bar in comparison}
    shared = sorted(left.keys() & right.keys())
    cutoff = min(primary[-1].time, comparison[-1].time) + step
    positions = {t: i for i, t in enumerate(shared)} if paired_calendar else {}
    window = alignment_bars if paired_calendar else alignment_bars * step
    events = []
    primary_swings, comparison_swings = swing_points(primary, period), swing_points(comparison, period)
    for label, values in primary_swings.items():
        high = label == "Swing high"
        direction = "bearish" if high else "bullish"
        sign = 1 if high else -1
        peer_label = comparison_swing(label, relationship)
        peer_sign = 1 if peer_label == "Swing high" else -1
        peers = pivots(comparison, comparison_swings[peer_label], period, step, paired_calendar)
        times = [positions[pivot.time] if paired_calendar else pivot.time for pivot in peers]
        next_peer = 0
        previous = None
        for pivot in pivots(primary, values, period, step, paired_calendar):
            # Wait until every possible comparison pivot in the window could be confirmed.
            target = positions[pivot.time] if paired_calendar else pivot.time
            if paired_calendar:
                last_required = target + period + alignment_bars
                if last_required >= len(shared):
                    break
                candidate_at = shared[last_required] + step
            else:
                candidate_at = pivot.confirmed_at + window
            if candidate_at > cutoff:
                break
            match = nearest_peer(times, target, window, next_peer)
            if match is None:
                continue
            peer = peers[match]
            next_peer = match + 1
            prior = previous
            previous = (pivot, peer)
            if prior is None:
                continue
            prior_left, prior_right = prior
            a = signed_change(pivot.price, prior_left.price, sign)
            b = signed_change(peer.price, prior_right.price, peer_sign)
            leader = divergence_leader(a, b, tolerance_bps)
            if leader is None:
                continue
            if (crossed_before_pivot(primary, prior_left, pivot, sign, tolerance_bps)
                    or crossed_before_pivot(comparison, prior_right, peer, peer_sign, tolerance_bps)):
                continue
            primary_leads = leader == "primary"
            laggard_series, reference = (right, prior_right.price) if primary_leads else (left, prior_left.price)
            laggard_pivot = peer if primary_leads else pivot

            laggard_sign = peer_sign if primary_leads else sign

            def broke_reference(bar: Bar) -> bool:
                return crosses_level(bar, reference, laggard_sign, tolerance_bps)

            if any(broke_reference(bar) for timestamp, bar in laggard_series.items()
                   if laggard_pivot.time < timestamp < candidate_at):
                continue
            transitions = [{"status": "SMT_CANDIDATE", "time": candidate_at}]
            confirmed_at = candidate_at if confirmation_bars == 0 else None
            if confirmed_at is not None:
                transitions.append({"status": "SMT_CONFIRMED", "time": confirmed_at})
            for count, timestamp in enumerate(shared[bisect_left(shared, candidate_at):], 1):
                if broke_reference(laggard_series[timestamp]):
                    transitions.append({"status": "SMT_INVALIDATED", "time": timestamp + step})
                    break
                if confirmed_at is None and count == confirmation_bars:
                    confirmed_at = timestamp + step
                    transitions.append({"status": "SMT_CONFIRMED", "time": confirmed_at})
            events.append({
                "id": f"{direction}:{prior_left.time}:{pivot.time}:{prior_right.time}:{peer.time}",
                "direction": direction, "leader": leader, "relationship": relationship,
                "pivot_fields": {"primary": "high" if high else "low", "comparison": "high" if peer_sign == 1 else "low"},
                "primary": {"previous": asdict(prior_left), "current": asdict(pivot)},
                "comparison": {"previous": asdict(prior_right), "current": asdict(peer)},
                "confirmed_at": confirmed_at, "status": transitions[-1]["status"], "transitions": transitions,
            })
    return sorted(events, key=lambda event: (event["transitions"][0]["time"], event["id"]))
