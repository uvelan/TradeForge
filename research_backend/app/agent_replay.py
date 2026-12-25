"""Historical signal checks only. Never manufacture a live quote or a paper fill."""

from . import agent_charges, db, paper_baselines
from .markets import history
from .markets.contracts import check

MINUTE = 60_000
HORIZON = 5
INDIA_HORIZON = 15
COOLDOWN = 15


def _direction(config, window):
    rule = config["rule"]
    if config["id"] == "FX_GAP_V1":
        bids = [dict(start_ms=t, end_ms=t+MINUTE, bid=dict(open=o, high=h, low=l, close=c))
                for t, o, h, l, c, _ in window]
        return paper_baselines._gap(rule, bids, bids[-1]["end_ms"])
    # India has traded closes only. Apply the cash trend condition to those
    # prices without passing trades off as a bid/ask readiness assessment.
    check(config["id"] == "CASH_TREND_V1" and
          rule["condition"] == "FAST_GT_SLOW_AND_NEW_CLOSE_GT_PREVIOUS", "Unknown rule", 409)
    prior = [bar[4] for bar in window[:-1]]
    rising = sum(prior[-rule["fast"]:])*rule["slow"] > sum(prior)*rule["fast"]
    return "BUY" if rising and window[-1][4] > prior[-1] else None


def _schedule(bars, candidates, cooldown, horizon=HORIZON):
    """Gate raw matches before reading outcomes, independently for each replay."""
    signals = []
    free_at = ready_at = overlapping = cooling = 0
    for i, side in candidates:
        at = bars[i][0]+MINUTE
        if at < free_at:
            overlapping += 1
            if not cooldown:  # Preserve the original stream including abstentions.
                signals.append(dict(at=at, side=side, skip="Overlap"))
            continue
        if at < ready_at:
            cooling += 1
            continue
        event = dict(at=at, side=side)
        signals.append(event)
        free_at = at+horizon*MINUTE
        ready_at = free_at+cooldown*MINUTE
        if i+horizon >= len(bars) or bars[i+horizon][0]+MINUTE != free_at:
            event["skip"] = "Gap or session end"
            continue
        opening, closing = bars[i+1][1], bars[i+horizon][4]
        move = (closing-opening) * (1 if side == "BUY" else -1)
        event.update(opening=opening, closing=closing, bps=move*10000/opening)
    return dict(signals=signals, cooldown=cooldown, overlapping=overlapping, cooling=cooling)


def _confirmed(bars, candidates, *, screen=None, horizon=HORIZON):
    """M1 trigger, last closed M5 direction and M15 range breakout, then spacing."""
    accepted, evidence = [], {}
    rejected = dict(history=0, direction=0, breakout=0)
    for i, side in candidates:
        at = bars[i][0]+MINUTE
        # UTC and IST quarter-hour boundaries coincide. These end indices
        # exclude the in-progress higher-timeframe candles, even mid-bucket.
        end5 = i+1-(at//MINUTE % 5)
        end15 = i+1-(at//MINUTE % 15)
        start = end15-30
        if start < 0 or at-bars[start][0] != (i+1-start)*MINUTE:
            rejected["history"] += 1
            continue
        buy = side == "BUY"
        opening, closing = bars[end5-5][1], bars[end5-1][4]
        if (closing-opening)*(1 if buy else -1) <= 0:
            rejected["direction"] += 1
            continue
        prior = bars[start:end15-15]
        edge = max(b[2] for b in prior) if buy else min(b[3] for b in prior)
        close15 = bars[end15-1][4]
        if (close15-edge)*(1 if buy else -1) <= 0:
            rejected["breakout"] += 1
            continue
        if screen and not screen(i, side, end5, end15, edge, rejected):
            continue
        accepted.append((i, side))
        evidence[at] = dict(m5_end=bars[end5-1][0]+MINUTE, m5_open=opening, m5_close=closing,
                            m15_end=bars[end15-1][0]+MINUTE, m15_close=close15, prior_edge=edge)
    result = _schedule(bars, accepted, COOLDOWN, horizon)
    for signal in result["signals"]:
        signal["confirmation"] = evidence[signal["at"]]
    return dict(result, rejected=rejected)


def _range(block):
    return max(b[2] for b in block)-min(b[3] for b in block)


def _selective(session, candidates, quotes, quantity, override, *, refined=False):
    bars, fx = session["bars"], session["venue"] == "FX"
    horizon = INDIA_HORIZON if refined and not fx else HORIZON
    tests = {}

    def screen(i, side, end5, end15, edge, rejected):
        t, opening, high, low, close, _ = bars[i]
        sign = 1 if side == "BUY" else -1
        spread = quotes.get(t, (None, None))[1]
        estimate = override if override is not None else sum(agent_charges.costs(
            session["venue"], side, close, close, quantity, spread, spread).values())
        if refined and not fx:
            # Both completed quarter-hours must cover the cost threshold.
            distance = min(_range(bars[end15-30:end15-15]), _range(bars[end15-15:end15]))
        else:
            distance = sorted(_range(bars[end-5:end]) for end in (end5, end5-5, end5-10))[1]
        typical = distance*quantity*100//session["scale"]
        if (close-edge)*sign <= 0:
            reason = "failed_hold"
        elif typical < 2*estimate:
            reason = "cost"
        elif (close-opening)*sign <= 0 or (2*close-high-low)*sign <= 0:
            reason = "momentum"
        elif fx and not any((b[3 if sign == 1 else 2]-edge)*sign <= 0 for b in bars[end15:i+1]):
            reason = "retest"
        elif refined and fx and abs(close-edge) > distance:
            reason = "extended"
        elif refined and fx and 2*abs(bars[end5-1][4]-bars[end5-5][1]) < _range(bars[end5-5:end5]):
            reason = "body"
        else:
            tests[t+MINUTE] = dict(typical=typical, estimate=estimate)
            return True
        rejected[reason] = rejected.get(reason, 0)+1
        return False

    result = _confirmed(bars, candidates, screen=screen, horizon=horizon)
    result["horizon"] = horizon
    for e in result["signals"]:
        e.update(tests[e["at"]])
    return result


def _pause(result, quantity, scale, capital, override):
    """Only settled trades affect the next decision, after the holding period and cooldown."""
    streak = 0
    for i, e in enumerate(result["signals"]):
        if "opening" not in e:
            continue
        reserve = e["reserve"] if override is None else override
        if e["opening"]*quantity*100//scale + reserve > capital:
            for field in ("opening", "closing", "bps", "charges", "reserve", "spread_source",
                          "held", "exit_reason", "exit_mark"):
                e.pop(field, None)
            e["skip"] = "Insufficient balance"
            rejected = result.setdefault("rejected", {})
            rejected["balance"] = rejected.get("balance", 0) + 1
            continue
        move = (e["closing"]-e["opening"])*(1 if e["side"] == "BUY" else -1)
        net = move*quantity*100//scale - (sum(e["charges"].values()) if override is None else override)
        capital += net
        streak = streak+1 if net < 0 else 0
        if streak == 2:
            result["paused_at"] = e["at"]+result.get("horizon", HORIZON)*MINUTE
            result["rejected"]["paused"] = len(result["signals"])-i-1
            del result["signals"][i+1:]
            break


def evaluate(session, quantity=None, capital=None, override=None):
    config = paper_baselines.definition(session)
    bars, size = session["bars"], config["lookback"]
    checks, candidates = 0, []
    for i in range(size-1, len(bars)):
        window = bars[i-size+1:i+1]
        if bars[i][0]-window[0][0] != (size-1)*MINUTE:
            continue
        checks += 1
        side = _direction(config, window)
        if side:
            candidates.append((i, side))
    original = _schedule(bars, candidates, 0)
    paced = _schedule(bars, candidates, COOLDOWN)
    fx = session["venue"] == "FX"
    quantity = quantity or (1000 if fx else 1)
    capital = (1_000_000 if fx else 10_000_000) if capital is None else capital
    quotes = agent_charges.spreads(session)
    mtf = _confirmed(bars, candidates)
    selective = _selective(session, candidates, quotes, quantity, override)
    refined = _selective(session, candidates, quotes, quantity, override, refined=True)
    for schedule in (original, paced, mtf, selective, refined):
        agent_charges.attach(session["venue"], schedule["signals"], quotes, quantity,
                             schedule.get("horizon", HORIZON))
    for schedule in (selective, refined):
        _pause(schedule, quantity, session["scale"], capital, override)
    return dict(id=session["id"], venue=session["venue"], symbol=session["symbol"],
                provider=session["provider"], basis=session["basis"], scale=session["scale"],
                first=bars[0][0], last=bars[-1][0]+MINUTE, count=len(bars),
                missing=session["missing"], rule=config["id"], checks=checks,
                signals=original["signals"], paced=paced, mtf=mtf, selective=selective, refined=refined,
                spread_minutes=len(quotes), priced_quantity=quantity)


def replay(day, cash=None, forex=None, scope="ALL"):
    # Apply the cap only to distinct listings in the requested market.
    records = db.rows("""WITH ranked AS (
        SELECT h.id,h.venue,h.symbol,h.count,h.created,
          row_number() OVER (PARTITION BY h.venue,h.symbol ORDER BY h.count DESC,h.created DESC,h.id) AS priority
        FROM market_hours h
        LEFT JOIN cash_revision r USING(id) WHERE h.day=? AND coalesce(r.blocked,0)=0 AND
        (?='ALL' OR h.venue=? OR (?='INDIA' AND h.venue IN ('NSE','BSE'))) AND
        ((h.venue='FX' AND h.provider='MT5' AND h.basis='BID'
          AND h.symbol IN ('EURUSD','GBPUSD','AUDUSD','NZDUSD')) OR
         (h.venue IN ('NSE','BSE') AND h.provider IN ('YAHOO','KITE_NSE','KITE_BSE','UPSTOX')
          AND h.basis='TRADE')))
        SELECT id,venue,symbol FROM ranked WHERE priority=1
        ORDER BY count DESC,created DESC,id LIMIT 101""", (day,scope,scope,scope))
    selected = {(row["venue"],row["symbol"]):row["id"] for row in records[:100]}
    results = []
    for (venue, symbol), key in sorted(selected.items(), key=lambda x: (x[0][0] == "FX", x[0])):
        session = history.read(key)
        check((session["venue"], session["symbol"], session["day"]) == (venue, symbol, day),
              "Session index mismatch", 409)
        settings = forex if venue == "FX" else cash
        results.append(evaluate(session, **(settings or {})))
    return dict(day=day, sessions=results, horizon=HORIZON, truncated=len(records)>100, order_authority=False)
