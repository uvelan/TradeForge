"""Compare closed higher-frame direction and lower-frame breakouts independently."""
import json
from datetime import date, timedelta

from . import agent_charges, agent_replay, config
from .agent_replay import COOLDOWN, HORIZON, INDIA_HORIZON, MINUTE
from .markets import history
from .markets.contracts import check, digest

# A day and week refer to provider trading sessions, not rolling minute counts.
PAIRS = (("m15_m1", 15, 1), ("h1_m5", 60, 5), ("h4_m15", 240, 15),
         ("d1_h1", "day", 60), ("w1_h4", "week", 240))


def _context(session):
    from .markets import research_inputs
    if session["provider"] in research_inputs.BROKERS:
        return research_inputs.warmup(session)
    path = config.MARKET_DIR/"replay-context"/(session["id"]+".json")
    if not path.exists():
        return None, {}
    data = json.loads(path.read_text(encoding="utf-8"))
    proof = data.pop("digest", None)
    check(data["session"] == session["id"] and digest(data) == proof, "Invalid replay context", 409)
    prior = history.read(data["previous"])
    day = date.fromisoformat(session["day"])
    monday = day - timedelta(days=day.weekday())
    daily = data["daily"]
    dates = [date.fromisoformat(b[0]) for b in daily]
    check(all(prior[k] == session[k] for k in ("venue","symbol","source","basis","scale","provider"))
          and prior["end"] <= session["start"] and prior["day"] == daily[-1][0]
          and dates == sorted(set(dates)) and dates[-1] < day, "Wrong warm-up session", 409)
    week = [b for b, d in zip(daily, dates) if monday-timedelta(days=7) <= d < monday]
    check(week, "Missing previous week", 409)
    return prior, {"day": daily[-1][1:], "week": _ohlc(week)}


def _ohlc(bars):
    return bars[0][1], max(b[2] for b in bars), min(b[3] for b in bars), bars[-1][4]


def _blocks(session, width):
    # Index by scheduled close. A missing minute invalidates its whole block.
    bars = session["bars"]
    start = session["start"]
    step = width*MINUTE
    result = {}
    for i, bar in enumerate(bars):
        end = bar[0]+MINUTE
        if (end-start) % step == 0 and i+1 >= width and bars[i+1-width][0] == end-step:
            result[end] = _ohlc(bars[i+1-width:i+1])
    return result


def _closed(frames, daily, higher, start, at):
    if isinstance(higher, str):
        return daily.get(higher)
    step = higher*MINUTE
    end = at-(at-start)%step
    return frames[higher].get(end) if end > start else None


def _support(frames, daily, start, at, sign):
    """Count each completed higher candle once. Gaps and dojis have no vote."""
    votes = []
    for key, higher, _ in PAIRS:
        candle = _closed(frames, daily, higher, start, at)
        if candle and (candle[3]-candle[0])*sign > 0:
            votes.append(key.split("_")[0].upper())
    return votes


def _pair(session, frames, previous, daily, higher, lower, quotes, quantity, capital, override, agreement,
          *, pool=None, key=None):
    bars = session["bars"]
    start = session["start"]
    fx = session["venue"] == "FX"
    horizon = HORIZON if fx else INDIA_HORIZON
    minimum = (4 if fx else 3) if agreement else 0
    accepted, evidence, rejected = [], {}, {}
    checks = 0
    for i, (t, *_) in enumerate(bars):
        at = t+MINUTE
        trigger = frames[lower].get(at)
        if not trigger:
            continue
        before = at-lower*MINUTE
        prior = previous.get(lower) if before == start else frames[lower].get(before)
        bias = _closed(frames, daily, higher, start, at)
        if not prior or not bias:
            rejected["history"] = rejected.get("history", 0)+1
            continue
        checks += 1
        o, h, low, close = trigger
        buy = bias[3] > bias[0]
        sign = 1 if buy else -1
        edge = prior[1] if buy else prior[2]
        if bias[3] == bias[0] or (not buy and not fx):
            reason = "bias"
        elif (close-o)*sign <= 0 or 2*abs(close-o) < h-low:
            reason = "trigger"
        elif (close-edge)*sign <= 0:
            reason = "edge"
        else:
            side = "BUY" if buy else "SELL"
            spread = quotes.get(t, (None, None))[1]
            estimate = override if override is not None else sum(agent_charges.costs(
                session["venue"], side, close, close, quantity, spread, spread).values())
            room = (bias[1]-bias[2])*quantity*100//session["scale"]
            if room < 2*estimate:
                reason = "cost"
            else:
                votes = _support(frames, daily, start, at, sign)
                proof = dict(bias_open=bias[0], bias_close=bias[3], edge=edge,
                             close=close, room=room, estimate=estimate)
                # The combined replay schedules once, before any individual pair's
                # cooldown or loss pause can remove an independent candidate.
                if pool is not None:
                    pool.append((i, side, key, dict(proof, support=votes)))
                if len(votes) < minimum:
                    reason = "agreement"
                else:
                    accepted.append((i, side))
                    evidence[at] = dict(proof, support=votes) if minimum else proof
                    continue
        rejected[reason] = rejected.get(reason, 0)+1
    result = agent_replay._schedule(bars, accepted, COOLDOWN, horizon)
    result.update(horizon=horizon, checks=checks, rejected=rejected,
                  slots=(session["end"]-start)//(lower*MINUTE))
    if minimum:
        result["required"] = minimum
    for signal in result["signals"]:
        signal["pair"] = evidence[signal["at"]]
    agent_charges.attach(session["venue"], result["signals"], quotes, quantity, horizon)
    agent_replay._pause(result, quantity, session["scale"], capital, override)
    return result


def compare(session, quantity, capital, override, *, agreement=False, pool=None):
    prior, daily = _context(session)
    frames = {width: _blocks(session, width) for _, _, width in PAIRS}
    previous = {}
    if prior:
        for width in frames:
            step = width*MINUTE
            last = prior["end"]-(prior["end"]-prior["start"])%step
            previous[width] = _blocks(prior, width).get(last)
    quotes = agent_charges.spreads(session)
    return {name: _pair(session, frames, previous, daily, high, low, quotes, quantity, capital, override, agreement,
                        pool=pool, key=name)
            for name, high, low in PAIRS if isinstance(high, int) or high in daily}
