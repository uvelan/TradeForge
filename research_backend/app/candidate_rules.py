"""Finite offline hypotheses over frozen native M1 evidence. Never dispatch or change a session."""

from itertools import combinations
import re

from . import paper_baselines, strategy_dispatch as dispatch
from .markets.contracts import canonical, digest


POLICY = "M1_CANDIDATE_V1"
MAX_TRIALS = 32
_FILTERS = ("SPREAD", "MOVE", "PEER")
# Fixed exploratory thresholds in native ticks, independent of a trial's observed outcome.
_LIMITS = {"FX_GAP_V1": (15, 20), "CASH_TREND_V1": (2, 3)}
_SETUP = {"FX_GAP_V1": ("THREE_BID_WICKS", "STRICT_GAP_AT_CLOSE"),
          "CASH_TREND_V1": ("FAST_ABOVE_SLOW", "HIGHER_BID_CLOSE")}


def _key(value):
    return type(value) is str and re.fullmatch("[a-f0-9]{64}", value)


def _header(cut):
    if (type(cut) is not dict or cut.keys() != {"pin", "item", "assessment"} or not _key(cut["pin"])
            or type(cut["assessment"]) is not dict):
        raise ValueError("Invalid frozen input")
    item = cut["item"]
    if (type(item) is not dict or item.keys() != set(dispatch.REQUIRED) or not _key(item["identity"])
            or type(item["tick_size"]) is not int or not 1 <= item["tick_size"] <= 10**8):
        raise ValueError("Invalid candidate instrument")
    return paper_baselines.definition(item)


def _issue(cut, template):
    data, item = cut["assessment"], cut["item"]
    if data.get("frame") != "M1":
        return "UNSUPPORTED_FRAME"
    if data.get("ready") is not True:
        return "NOT_READY"
    if (not paper_baselines._aligned(item, data, template["lookback"])
            or not 0 < data["at_ms"] < 253402300800000
            or type(data["lookback"]) is not int
            or any(type(data["primary"][k]) is not int for k in
                   ("available_bars", "expected_close_ms", "last_close_ms"))
            or data["primary"].get("reasons") != []):
        return "INVALID_CUT"
    bars, features = data["bars"], data.get("features")
    # freeze() pins the observed executable spread separately from the last closed bar.
    # It cannot be inferred from that candle. Recompute all the close-derived quantities.
    if (type(features) is not dict or type(features.get("spread")) is not int
            or not 0 <= features["spread"] < 10**12 or features["spread"] % item["tick_size"]):
        return "INVALID_SPREAD"
    expected = dict(spread=features["spread"])
    for side in ("bid", "ask"):
        closes = [bar[side]["close"] for bar in bars]
        expected[side+"_sma"] = (sum(closes)+len(closes)//2)//len(closes)
        expected[side+"_change"] = closes[-1]-closes[0]
    if features != expected or any(type(v) is not int for v in features.values()):
        return "FEATURE_MISMATCH"
    return None


def _peer_issue(cut, peer):
    if peer is None:
        return "PEER_MISSING"
    try:
        template = _header(peer)
    except ValueError:
        return "PEER_UNAVAILABLE"
    a, b = cut["item"], peer["item"]
    if (a["identity"] == b["identity"] or a["symbol"] == b["symbol"]
            or (a["venue"] == "FX") != (b["venue"] == "FX")):
        return "PEER_INCOMPATIBLE"
    # Equal close times alone do not establish equal knowledge times.
    if cut["assessment"]["at_ms"] != peer["assessment"].get("at_ms"):
        return "PEER_MISALIGNED"
    if _issue(peer, template):
        return "PEER_UNAVAILABLE"
    if cut["assessment"]["primary"]["last_close_ms"] != peer["assessment"]["primary"]["last_close_ms"]:
        return "PEER_MISALIGNED"
    return None


def _relative(series):
    delta = series[-1]*(len(series)-1)-sum(series[:-1])
    return "HIGHER" if delta > 0 else "LOWER" if delta < 0 else "UNCHANGED"


def _context(cut, template, issue, peer_issue):
    item, data = cut["item"], cut["assessment"]
    spread_limit, move_floor = _LIMITS[template["id"]]
    result = dict(**item, horizon="INTRADAY", frame="M1", lookback=template["lookback"],
                  session="UNKNOWN", trend="UNKNOWN", volatility="UNKNOWN", spread="UNKNOWN",
                  activity="UNKNOWN", events="UNKNOWN", peer=peer_issue or "READY", reason=issue,
                  cutoff_ms=None, at_ms=None, bid_change=None, spread_ticks=None,
                  max_spread_ticks=spread_limit, min_move_ticks=move_floor, range_ticks=None, quote_count=None)
    if issue:
        return result
    bars, tick = data["bars"], item["tick_size"]
    ranges = [(r["bid"]["high"]-r["bid"]["low"])//tick for r in bars]
    counts = [r["count"] for r in bars]
    move = data["features"]["bid_change"]
    spread = data["features"]["spread"]//tick
    # These are descriptive comparisons with the preceding bars, never exchange volume or a forecast.
    result.update(at_ms=data["at_ms"], cutoff_ms=data["primary"]["last_close_ms"], session="OPEN",
                  trend="UP" if move > 0 else "DOWN" if move < 0 else "FLAT",
                  spread="WITHIN_LIMIT" if spread <= spread_limit else "WIDE", spread_ticks=spread,
                  bid_change=move, volatility=_relative(ranges), range_ticks=ranges[-1],
                  activity=_relative(counts), quote_count=counts[-1])
    return result


def _plans(family):
    # The product of three optional filters includes every one-component ablation.
    for size in range(len(_FILTERS)+1):
        for parts in combinations(_FILTERS, size):
            version = "_".join((family, *parts))
            yield version, parts, "M1", ()
    # These negative controls travel through the same compatibility checks as the other trials.
    yield family+"_VOLUME", ("TRADED_VOLUME",), "M1", ()
    yield family+"_M5", (), "M5", ()
    yield family+"_OPPOSITE", (), "M1", ("BUY", "SELL")
    yield family+"_COPY", (), "M1", ()


def _reject(grammar):
    if grammar["frame"] != "M1":
        return "UNSUPPORTED_FRAME"
    if any(part not in _FILTERS for part in grammar["confirmation"]):
        return "UNSUPPORTED_COMPONENT"
    if len(set(grammar["required_sides"])) > 1:
        return "CONTRADICTORY_DIRECTIONS"
    return None


def _trials(context, template, peer_id):
    family = template["id"]
    setup, trigger = _SETUP[family]
    tick = context["tick_size"]
    seen, by_parts = {}, {}
    for version, parts, frame, directions in _plans(family):
        grammar = dict(setup=setup, confirmation=list(parts), trigger=trigger, frame=frame,
                       required_sides=list(directions), directions=list(template["directions"]),
                       entry="PAPER_SESSION_NEXT_ELIGIBLE_QUOTE", invalidation="PAPER_SESSION_CANCEL_OR_EXPIRE",
                       exit="PAPER_SESSION_STOP_TARGET_OR_TIME", management="PAPER_SESSION_PROTECTION")
        terms = dict(max_spread=context["max_spread_ticks"]*tick if "SPREAD" in parts else None,
                     min_move=context["min_move_ticks"]*tick if "MOVE" in parts else None,
                     peer=peer_id if "PEER" in parts else None)
        # This digest is identical to the dispatcher's when every dependency is bound.
        definition = digest([template, terms])
        rejected = _reject(grammar)
        if rejected or ("PEER" in parts and peer_id is None):
            definition = digest([template, terms, grammar])
        duplicate = seen.get(definition)
        if duplicate:
            rejected = "DUPLICATE_DEFINITION"
        trial_id = digest([POLICY, dispatch.POLICY, context["identity"], version, definition, grammar])
        without = []
        if rejected:
            role = "REJECTED"
        else:
            role = "BASELINE" if not parts else "SINGLE" if len(parts) == 1 else "COMBINATION"
            without = [by_parts[tuple(p for p in parts if p != omitted)] for omitted in parts]
            seen[definition] = by_parts[parts] = trial_id
        yield dict(id=trial_id, version=version, family=family, definition=definition, role=role,
                   terms=terms, grammar=grammar, without=without, duplicate_of=duplicate, reason=rejected)
    skip = digest([POLICY, "NO_ACTION", context["identity"]])
    yield dict(id=skip, version="NO_ACTION", family=family, definition=skip, role="NO_ACTION",
               terms={}, grammar={}, without=[], duplicate_of=None, reason="ABSTAIN")


def generate(cut: dict, peer: dict | None = None) -> dict:
    """Evaluate a closed grammar on a trusted dispatch.freeze snapshot. No caller-defined predicates."""
    template = _header(cut)
    issue = _issue(cut, template)
    peer_issue = "PEER_UNAVAILABLE" if issue else _peer_issue(cut, peer)
    peer_id = peer["item"]["identity"] if peer_issue is None else None
    context = _context(cut, template, issue, peer_issue)
    trials = list(_trials(context, template, peer_id))
    if len(trials) > MAX_TRIALS:
        raise ValueError("Candidate budget exceeded")
    # Evaluate one pinned native baseline per usable instrument, never one per combination.
    values = {}
    if not issue:
        values["primary"] = dispatch._features(canonical(cut))
    if not peer_issue:
        values[peer_id] = dispatch._features(canonical(peer))
    for trial in trials:
        needs_peer = "PEER" in trial["grammar"].get("confirmation", [])
        trial["side"] = None
        if trial["role"] == "REJECTED":
            trial["status"] = "REJECTED"
        elif trial["role"] == "NO_ACTION":
            trial["status"] = "NO_SIGNAL"
        elif issue or (needs_peer and peer_issue):
            trial.update(status="UNAVAILABLE", reason=issue or peer_issue)
        else:
            rule = dispatch.Rule(trial["version"], **trial["terms"])
            outcome = dispatch._test(rule, "primary", rule.peer, values)
            trial.update(status=outcome["status"], side=outcome["side"],
                         reason=outcome["reason"] or outcome["status"])
    return dict(policy=POLICY, order_authority=False, context=context, trials=trials)
