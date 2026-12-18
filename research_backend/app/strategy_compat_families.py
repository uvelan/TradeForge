"""Paper-session templates, cash and daily rule versions, and native local studies."""
import json
from typing import get_args

from . import paper_baselines, recording_watch, strategy_catalog
from .markets import daily_engine, portfolio, structure
from .markets.contracts import Instrument, digest
from .strategy_compat import Excluded

CASH_CALENDAR = "Dated NSE or BSE segments in IST. Restart continuity after each break."
VENUES = ["NSE", "BSE"]


def _baseline(venue, symbol=None):
    fx = venue == "FX"
    definition = paper_baselines.definition(dict(venue=venue, symbol=symbol or "EXAMPLE"))
    # Cash registration occurs at session creation. Pin the actual family rule
    # without inventing a registered listing or a currently tradable symbol.
    if not symbol:
        definition.pop("symbol")
    return dict(engine="baseline", raw=definition, source_ref=definition["id"]+"/"+(symbol or venue),
                title=(symbol+" M1 gap formation" if fx else venue+" M1 bid-close trend"),
                family=definition["id"], schema_version=definition["schema_version"], version="1",
                market="FX" if fx else "INDIA", venues=[venue], symbols=[symbol] if symbol else [],
                horizon="Intraday", timeframes=["M1"], peers=[], price_basis="BID signal, executable BID/ASK",
                calendar="New York weekly FX session" if fx else CASH_CALENDAR,
                data_requirements=["Fresh pinned two-sided recorder book", "Dated paper registry",
                                   "MT5 ticks" if fx else "Kite or Upstox top-of-book size"],
                warmup=f"{definition['lookback']} contiguous closed M1 bars plus overlap confirmation",
                decision_time="First eligible review after M1 close and two-second overlap",
                entry="Next eligible quote after reservation latency. Fill or kill.",
                invalidation="Mapping, gap, spread, risk, first-quote or depth check fails",
                expiry="Session expiry and entry cutoff from the paper agreement",
                management="Protective stop, target and close policy. A depth-limited exit may be partial.",
                cost_model="Spread, slippage and lot commission" if fx else "Spread, slippage and cash fees",
                resource_budget="Up to four lanes. One reserved attempt per lane and paper session.",
                state="PAPER_ELIGIBLE", capabilities=["Shared paper session"],
                reasons=["Requires an explicit paper session, registry, fresh quotes and risk approval. "
                         "No live order path."], lesson="paper.reservations.v1")


def _cash(signal, rules=None):
    gates = rules.gates() if rules else []
    peers = sorted({g.comparison for g in gates if g.comparison})
    warm = max([rules.window+1 if rules else 6]+[(g.lookback+1)*g.minutes for g in gates])
    reasons = ["The shared cash template uses bid closes. This strategy requires traded volume and VWAP."]
    capabilities = ["Cash forward simulation"]
    if rules and rules.manual_paper:
        capabilities = ["Manual cash simulation"]
        reasons.append("Manual instructions replace automatic signals and exclude bar backtests.")
    elif rules and (rules.depth or rules.latency_ms):
        reasons.append("Depth or latency requires forward observations. Bar backtests are excluded.")
    else:
        capabilities.extend(["Cash portfolio backtest", "Chronological selection"])
    needs = ["Complete exchange-aligned trade minutes with volume"]
    if peers:
        needs.append("Same-provider peer minutes at the identical close")
    if rules and rules.depth:
        needs.append("Displayed bid and ask size")
    if rules and rules.sector_limit_bps < 10000:
        needs.append("Dated sector assignments")
    if rules and rules.tariffs:
        needs.append("One applicable fee schedule per session")
    if rules:
        needs.append(f"{rules.window} preceding minutes and {rules.volume_pct}% volume threshold")
        needs.extend(sorted({f"{g.pattern} over {g.lookback} prior M{g.minutes} intervals" for g in gates}))
    if rules and not rules.manual_paper:
        if signal=="TREND" and rules.window==5:
            reasons.append("A five-bar trend window makes both averages identical. This rule requires a difference.")
            capabilities.clear()
        if warm > 1440:
            reasons.append("A structure window exceeds one full day. The session resets before it can qualify.")
            capabilities.clear()
    raw = None if rules else dict(signal=signal, schema=portfolio.Rules.model_json_schema())
    return dict(engine="cash", raw=raw,
                source_ref="cash/"+signal, title={"RANGE":"Opening range", "TREND":"Trend continuation",
                "VWAP":"VWAP reclaim"}[signal], family=signal, version="Portfolio 4 / forward 5",
                schema_version=None, market="INDIA", symbols=[], venues=VENUES, horizon="Intraday",
                data_requirements=needs, price_basis="Trade OHLCV. Forward orders use the executable book.",
                calendar=CASH_CALENDAR, warmup=(f"At least {warm} closed M1 bars with aligned gates" if rules
                                               else "Configured window plus one closed M1 bar and gate history"),
                timeframes=sorted({"M1", *(f"M{g.minutes}" for g in gates)}), peers=peers,
                decision_time="Common completed minute. Opening range requires the session opening.",
                entry=("Operator instruction" if rules and rules.manual_paper else
                       "Next minute open in replay or first eligible later quote in forward simulation"),
                invalidation="Reject incomplete structure, invalidation groups, missing peers or a daily halt",
                expiry="Forward signal expires one minute after the decision bar closes. Flat at session end.",
                management=((f"Stop {rules.stop} bps and {rules.reward}R target" if rules else "Stop and target")
                            +(", partial exit" if rules and rules.partial else "")
                            +(", trailing stop" if rules and rules.trailing else "")),
                cost_model=((f"{rules.slip} paise slippage and {rules.latency_ms} ms latency"
                             if rules else "Slippage in paise") + " plus per-fill brokerage, taxes and exchange charges"),
                resource_budget="Up to 500 input sessions and 24 structure gates"
                                +(f", {rules.slots} slots" if rules else ""),
                capabilities=capabilities, reasons=reasons, state="RESEARCH_ONLY" if capabilities else "SUSPENDED",
                lesson="cash.signal."+signal.lower())


def _daily(market, rule):
    method = rule.method
    return dict(engine="daily", raw=rule.model_dump(), source_ref="daily/"+market+"/"+method,
                title="Daily "+("moving average" if method=="SMA" else "channel breakout"), family=method,
                version=str(daily_engine.VERSION), schema_version=None, market=market, symbols=[],
                venues=["FX"] if market=="FX" else VENUES, horizon="Daily / swing",
                data_requirements=["Verified daily bars", "Next eligible opening price"],
                price_basis="Daily close signal, next open execution",
                calendar="Dated daily source sessions. No synthetic intervening bars.",
                warmup=f"{rule.slow + int(method=='BREAKOUT')} completed daily bars", timeframes=["D1"], peers=[],
                decision_time="After the daily close", entry="Long at the next open after a positive transition",
                invalidation=("Fast average no longer above the slow average" if method=="SMA"
                              else "Close below the preceding fast-window low"),
                expiry="Hold until the exit condition or end of the study",
                management="Unleveraged long-only allocation, round down to a whole lot",
                cost_model=f"{rule.fee_bps:g} bps fee, {rule.sell_bps:g} bps sell surcharge, "
                           f"{rule.spread_bps:g} bps spread, {rule.slippage_bps:g} bps slippage, "
                           f"{rule.financing_bps:g} bps financing, minimum charge {rule.minimum:g}",
                resource_budget="One instrument per evaluation. Slow window up to 500 bars.",
                state="RESEARCH_ONLY", capabilities=["Daily historical simulation", "Daily signal review"],
                reasons=["No persistent overnight execution or shared holding reconciliation."],
                lesson="daily.method."+method.lower())


def _saved(row, data, spec, rules):
    if digest(data) != row["id"] or any(data[k] != row[k] for k in ("name", "venue", "revision")):
        raise Excluded("The rule digest or its saved venue, name or revision does not match.")
    return dict(spec, raw=data, config_digest=digest(rules.model_dump()), source_ref=row["id"],
                origin="SAVED", title=data["name"], version=str(data["revision"]), venues=[data["venue"]])


def cash_saved(row):
    body = json.loads(row["payload"])
    if body["venue"] not in VENUES:
        raise ValueError("Invalid cash venue")
    rules = portfolio.Rules.model_validate(body["rules"])
    return _saved(row, body, _cash(rules.signal, rules), rules)


def daily_saved(row):
    body = json.loads(row["payload"])
    inst = Instrument(venue=body["venue"], symbol=body["symbol"])
    rules = daily_engine.Rules.model_validate(body["data"]["rules"])
    if (body["kind"] != "RULE" or inst.symbol != row["symbol"] or
            rules.account != "QUOTE" and not (inst.venue=="FX" and inst.symbol.startswith("USD"))):
        raise ValueError("Invalid daily binding")
    spec = _daily("FX" if inst.venue=="FX" else "INDIA", rules)
    return _saved(row, body, dict(spec, symbols=[inst.symbol]), rules)


def _feature(engine, key, title, lesson, *, warmup, frames, peer=False, config=None):
    cash = engine=="cash"
    watch = engine=="watch"
    return dict(engine=engine, raw=dict(key=key, config=config), source_ref=engine+"/"+key, title=title,
                family="Cash confirmation" if cash else "Recorder watch" if watch else "FX confirmation",
                version="1", schema_version=2 if engine=="builder" and key in strategy_catalog.MODELS else None,
                market="INDIA" if cash else "FX", venues=VENUES if cash else ["FX"], symbols=[],
                horizon="Intraday", timeframes=frames, peers=["Aligned comparison instrument"] if peer else [],
                data_requirements=["Closed and contiguous bars"]+(
                    ["Confirmed peer observations at the same cutoff"] if peer else []),
                price_basis="Trade OHLCV" if cash else "Recorded bid or ask" if watch else "Bound producer basis",
                calendar=CASH_CALENDAR if cash else "Source session and caller calendar",
                warmup=warmup, decision_time="First cutoff with all required evidence available",
                entry="No independent entry", invalidation="Missing or stale evidence blocks confirmation",
                expiry="Caller evidence window", management="No position management", cost_model="No fills",
                resource_budget="Recorder window under eight hours" if watch else "Within the parent rule budget",
                state="RESEARCH_ONLY", capabilities=["Recorded alert" if watch else "Condition only"],
                reasons=["Requires a separate entry, expiry, exit and risk contract."], lesson=lesson)


def _features():
    for key, version in strategy_catalog.VERSIONS.items():
        spec = _feature("builder", key, key.replace("_"," ").title(), "builder.v2.indicators."+key.lower(),
                        warmup="Producer minimum and upstream dependencies", frames=["M5","H1"] if key=="CRT"
                        else ["M1","M5"], peer=key=="SMT", config=strategy_catalog.DEFAULTS[key])
        yield dict(spec, version="Algorithm "+str(version[0]))
    for key, lesson, frames, peer in (
        ("MSS", "strategy.mss", ["M1","M3","M5","M15","H1"], False),
        ("CISD", "crt.confirm.cisd", ["M1","M3","M5","M15","H1"], False),
        ("London CISD", "strategy.london_setup", ["M1","M15"], True),
        ("Session window", "builder.v2.unsupported.session_membership", ["M1","M5"], False)):
        spec = _feature("builder" if key.startswith(("London","Session")) else "crt", key, key, lesson,
                        warmup="Complete reference and confirmation windows", frames=frames, peer=peer)
        if key=="Session window":
            spec.update(capabilities=["Calendar gate"], reasons=[strategy_catalog.UNSUPPORTED["SESSION_MEMBERSHIP"]])
        if key=="London CISD":
            spec.update(symbols=["EURUSD"], peers=["GBPUSD"])
        yield spec
    for key in get_args(structure.Structure.model_fields["pattern"].annotation):
        yield _feature("cash", key, "Cash "+key, "cash.structure.pattern."+key.lower(),
                       warmup="Configured lookback plus one complete interval", peer=key in ("SMT","PSP"),
                       frames=[f"M{m}" for m in get_args(structure.Structure.model_fields["minutes"].annotation)],
                       config=structure.Structure.model_json_schema())
    fields = recording_watch.Rule.model_fields
    for key in get_args(fields["kind"].annotation):
        rule = recording_watch.Rule(name=key, kind=key, level=1 if key=="LEVEL_CROSS" else None,
                                    lookback=2 if key=="BREAKOUT" else None)
        warm = "Lookback plus one completed bar" if key=="BREAKOUT" else f"{rule.width} completed bars"
        frames = [frame for frame in get_args(fields["frame"].annotation)
                  if rule.width * recording_watch.FRAMES[frame] < 480]
        yield _feature("watch", key, "Watch "+key.replace("_"," ").lower(), "watch.kind."+key.lower(),
                       warmup=warm, frames=frames,
                       config=recording_watch.Rule.model_json_schema())


def builtins():
    for symbol in paper_baselines._FX:
        yield _baseline("FX", symbol)
    for venue in VENUES:
        yield _baseline(venue)
    for signal in get_args(portfolio.Rules.model_fields["signal"].annotation):
        yield _cash(signal)
    yield dict(_cash("RANGE"), source_ref="cash/opening-study", family="Opening range study",
               title="Single-session opening range", raw=dict(range_minutes=15, volume_pct=150),
               warmup="15 opening trade minutes plus a later volume-confirmed breakout",
               capabilities=["Single-session study"], entry="Next eligible minute open",
               cost_model="Configured friction, fixed charge and cost in basis points",
               expiry="Session end", resource_budget="One symbol and session")
    for market in ("FX","INDIA"):
        for method in get_args(daily_engine.Rules.model_fields["method"].annotation):
            yield _daily(market, daily_engine.Rules(method=method))
    yield from _features()
