"""Closed-prefix CRT signal adapter and one-pass executable quote simulation."""
from itertools import groupby

import numpy as np

from . import crt_entries, crt_ny, crt_peers, crt_phase7, crt_sessions, three_candle_crt as crt
from .midnight_market import Bar
from .parity_crt_cases import DURATION, HOUR

EMPTY = np.empty((0, 3), dtype=np.int64)


def _candles(tape, seconds):
    """Emit only at completed bucket boundaries, preserving equal-time quote order."""
    for index, group in groupby(tape, key=lambda q: q[0]//(seconds*1000)):
        prices = [bid for _, bid, _ in group]
        yield Bar(index*seconds, prices[0], max(prices), min(prices), prices[-1], len(prices))


def _execute(order, quotes, deadline, expiry=None):
    """Replay resting limits independently from the historical NumPy masks."""
    side = 1 if order["direction"] == "long" else -1
    stop, target, price = order["stop"], order["target"], order["entry"]
    armed = order.get("armed_ms", order.get("armed", order["confirmed"])*1000)
    if min(side*(price-stop), side*(target-price)) <= 0:
        return dict(order, status="invalid_geometry")
    fill = None
    for ms, bid, ask in quotes:
        if ms <= armed:
            continue
        if fill is None:
            if ms >= min(deadline, expiry or deadline):
                break
            executable = ask if side == 1 else bid
            if side*(executable-price) <= 0:
                fill = ms
            elif min(side*(bid-stop), side*(target-bid)) <= 0:
                return dict(order, status="cancelled")
            else:
                continue
        mark = bid if side == 1 else ask
        if side*(mark-stop) <= 0:
            status = "stop"
        elif side*(mark-target) >= 0:
            status, mark = "target", target
        elif ms >= deadline:
            status = "time"
        else:
            continue
        return dict(order, status=status, fill_ms=fill, exit_price=mark, exit_ms=ms)
    return dict(order, status="unresolved_fill", fill_ms=fill) if fill else dict(order, status="expired")


def _order(side, at, entry, stop, target):
    return dict(direction="long" if side == 1 else "short", confirmed=at, entry=entry, stop=stop, target=target)


def _gap(history, width, side):
    zone = next(crt_entries.formations(history[-3:], width, {}), None)
    if zone and zone.side == side and side*(history[-1].c-zone.entry) > 0:
        return zone


def _parent(ref, w, day, start, end):
    # M3 closes drive both the M15 and H4 projections. The peer cursor advances
    # only as far as the corresponding completed M15 observation.
    high, middle, child = [], [], []
    peer = iter(_candles(w.peer, 900))
    pairs = {}
    gate = child_gate = None
    deadline = (end-crt.EXIT_LEAD)*1000
    for bar in _candles(w.quotes, 180):
        child.append(bar)
        now = bar.t+180
        if now*1000 >= deadline:
            break
        if len(child)%5 == 0:
            candle = crt_phase7.aggregate(child[-5:])
            middle.append(candle)
            other = next(peer, None)
            if other:
                pairs[other.t] = other
            if now <= start:
                if len(middle)%16 == 0:
                    high.append(crt_phase7.aggregate(middle[-16:]))
                if now == start:
                    setup = crt.setup(high)
                    if not setup:
                        return dict(status="no_setup", known_ms=start*1000)
                    side, stop, target = setup.side, setup.stop, setup.target
                    prior = middle[-64:]
                    middle_start, child_start = len(middle), len(child)
                continue
            if not gate or ref == "crt/phase2":
                if candle.h >= max(stop, target) or candle.l <= min(stop, target):
                    return dict(status="level_passed")
                if not gate:
                    hit = crt.confirmation(middle[middle_start-len(prior):-1], candle, side, "CISD")
                    if not hit:
                        continue
                    gate = now
                    if ref == "crt/phase1":
                        return _execute(_order(side, now, hit[0], stop, target), w.quotes, deadline)
                    if ref != "crt/phase2":
                        base = dict(start=start, confirmed=gate, raid=setup.raid.record(), first=setup.first.record(),
                                    direction="long" if side == 1 else "short")
                        proof = crt_peers.check(base, prior, middle[middle_start:], 900, {b.t:b for b in middle}, pairs)
                        if proof["reason"] != "passed":
                            return dict(status=proof["reason"], intermediate=gate)
                if ref == "crt/phase2":
                    zone = _gap(middle, 900, side)
                    if zone and min(stop, target) < zone.entry < max(stop, target):
                        return _execute(_order(side, now, zone.entry, stop, target), w.quotes, deadline)
        if not gate or ref == "crt/phase2" or bar.t < gate:
            continue
        if bar.h >= max(stop, target) or bar.l <= min(stop, target):
            return dict(status="level_passed")
        if not child_gate:
            hit = crt.confirmation(child[child_start-64:-1], bar, side, "CISD")
            if not hit:
                continue
            child_gate = now
            if ref == "crt/phase3":
                return _execute(_order(side, now, hit[0], stop, target), w.quotes, deadline)
        zone = _gap(child, 180, side)
        if not zone or zone.impulse < gate or not min(stop, target) < zone.entry < max(stop, target):
            continue
        name = crt_sessions.window_at(now)
        if not name:
            return dict(status="outside_session")
        if side*(2*zone.entry-setup.first.l-setup.first.h) > 0:
            return dict(status="wrong_half")
        expiry = crt_sessions.bounds(day, name)[1]*1000
        return _execute(_order(side, now, zone.entry, stop, target), w.quotes, deadline, expiry)
    return dict(status="no_zone" if child_gate or gate and ref == "crt/phase2" else "no_confirmation")


def _session(w, start, end):
    history, side, confirmed = [], 0, None
    for bar in _candles(w.quotes, 60):
        if bar.t+60 >= end:
            break
        if bar.t >= start-900:
            if not side:
                ref = crt_phase7.aggregate(history[-15:])
                side = crt_sessions.sweep(bar, ref)
                if side:
                    sweep = bar.t
                    stop, target = (bar.l-1, ref.h) if side == 1 else (bar.h+1, ref.l)
            else:
                if bar.h >= max(stop, target) or bar.l <= min(stop, target):
                    return dict(status="level_passed")
                if not confirmed and bar.t+60 >= start and crt.confirmation(history[-64:], bar, side, "CISD"):
                    confirmed = bar.t+60
                if confirmed:
                    zone = _gap(history[-2:]+[bar], 60, side)
                    if zone and zone.impulse > sweep:
                        return _execute(_order(side, bar.t+60, zone.entry, stop, target), w.quotes, end*1000)
        history.append(bar)
    return dict(status="no_sweep" if not side else "no_zone" if confirmed else "no_confirmation")


def _retest(ref, w, setup, end, deadline):
    """After the hourly setup freezes, break on an observed tick or a completed M5 only."""
    side = 1 if setup["direction"] == "long" else -1
    level = setup["break_level"]
    tick_mode = ref == "crt/ny-intrabar"
    start = setup["intermediate"]*1000
    armed = start if side*(setup["raid"]["c"]-level) > 0 else None
    last = None
    for ms, group in groupby(w.quotes, key=lambda q: q[0]):
        if ms < start:
            continue
        if ms >= end*1000:
            break
        if last and not tick_mode and (last[0]//300000+1)*300000 <= ms and side*(last[1]-level)>0:
            armed = (last[0]//300000+1)*300000
        if armed and ms > armed:
            break
        for _, bid, _ in group:
            if min(side*(bid-setup["stop"]), side*(setup["target"]-bid)) <= 0:
                return dict(status="level_passed", known_ms=ms)
            if tick_mode and side*(bid-level) > 0:
                armed = ms
            last = ms, bid
        if armed:
            break
    if armed is None:
        return dict(status="no_break")
    return _execute(dict(setup, armed_ms=armed, confirmed=armed//1000), w.quotes, deadline, end*1000)


def _ny(ref, w, day, first, start, settings):
    phase7 = ref == "crt/phase7"
    deadline = (first+86400-crt.EXIT_LEAD)*1000
    end = crt_sessions.bounds(day, "NY AM")[1]
    hours, other, minutes, paired = [], [], [], []
    peer = iter(_candles(w.peer, 300))
    result = dict(status="data_gap")
    for bar in _candles(w.quotes, 300):
        now = bar.t+300
        if now >= end:
            break
        minutes.append(bar)
        row = next(peer, None)
        if row:
            paired.append(row)
        if len(minutes)%12 == 0:
            hours.append(crt_phase7.aggregate(minutes[-12:]))
            if row:
                other.append(crt_phase7.aggregate(paired[-12:]))
        if phase7 and now >= start+HOUR:
            # Evaluate the native setup only on closed prefixes, with execution
            # deliberately unavailable. Freeze the first eligible order.
            offset = (crt_phase7.PRE_NY_HOURS-1)*crt_phase7.PER_HOUR
            result = crt_phase7.attempt(day, w.previous, hours, other, minutes[offset:], paired[offset:], EMPTY, None)
            if "armed" in result:
                return _execute(result, w.quotes, deadline, end*1000)
        elif not phase7 and now >= start and len(minutes)%12 == 0:
            offset = (crt_phase7.PRE_NY_HOURS-2)*crt_phase7.PER_HOUR
            result = crt_ny.attempt(day, w.previous, hours, other, minutes[offset:], EMPTY, None, settings)["close"]
            if "break_level" in result:
                return _retest(ref, w, result, end, deadline)
    return result


def replay(ref, window, bounds, settings):
    day, first, start, end = bounds
    if ref == "crt/sessions":
        return _session(window, start, end)
    if ref in ("crt/phase7", "crt/ny-close", "crt/ny-intrabar"):
        return _ny(ref, window, day, first, start, settings)
    return _parent(ref, window, day, start, end)
