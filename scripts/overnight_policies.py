# scripts/overnight_policies.py
from collections.abc import Mapping
import math
from fractions import Fraction

VOTERS = ("ml", "gemma", "bonsai", "quant")
ARMS = ("G", "H", "I", "J", "K", "L")
WINDOW_MS, STOP_PTS, TARGET_PTS = 60_000, 100, 300
MAX_HOLDS, MAX_GROSS_BPS, MAX_SPREAD = 2, 150, 25


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_pos(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def _res(verdict, reason, detail, now_ms):
    return {"verdict": verdict, "reason": reason, "detail": detail[:219], "finished_ms": now_ms, "latency_ms": 0}


def _in_win(ts, close_ms, at_ms, now_ms):
    return _is_int(ts) and close_ms <= at_ms <= ts <= now_ms < close_ms + WINDOW_MS


def _chk_facts(facts):
    if not isinstance(facts, Mapping):
        return "facts missing"
    req = ("side", "close_ms", "spread", "low", "high", "stop_points", "target_points", "bars")
    if any(k not in facts for k in req):
        return "facts incomplete"
    if facts["side"] not in ("BUY", "SELL"):
        return "invalid side"
    if not (_is_int(facts["close_ms"]) and _is_int(facts["spread"]) and facts["spread"] >= 0):
        return "invalid close_ms/spread"
    if not (_is_int(facts["low"]) and _is_int(facts["high"]) and facts["high"] >= facts["low"]):
        return "invalid low/high"
    if not (_is_int(facts["stop_points"]) and facts["stop_points"] == STOP_PTS):
        return "invalid stop_points"
    if not (_is_int(facts["target_points"]) and facts["target_points"] == TARGET_PTS):
        return "invalid target_points"
    bars = facts["bars"]
    if not isinstance(bars, (list, tuple)) or len(bars) != 3:
        return "bars must have 3 candles"
    for b in bars:
        if not isinstance(b, Mapping) or any(k not in b or not _is_int(b[k]) for k in ("open", "high", "low", "close")):
            return "invalid bar fields"
        if not (b["low"] <= b["open"] <= b["high"] and b["low"] <= b["close"] <= b["high"]):
            return "invalid bar ohlc"
    return None


def _chk_risk(risk):
    if not isinstance(risk, Mapping) or any(k not in risk for k in ("open", "pending", "gross_risk_bps", "unpriced")):
        return "risk incomplete"
    if not all(_is_int(risk[k]) and risk[k] >= 0 for k in ("open", "pending", "gross_risk_bps")):
        return "invalid risk ints"
    return None if isinstance(risk["unpriced"], bool) else "invalid risk unpriced"


def _chk_weights(weights):
    if not isinstance(weights, Mapping) or set(weights) != set(VOTERS):
        return "weights must map ml,gemma,bonsai,quant"
    return None if all(_is_pos(weights[k]) for k in VOTERS) else "weights must be finite > 0"


def _chk_ctx(ctx, close_ms, at_ms, now_ms):
    if not isinstance(ctx, Mapping) or not isinstance(ctx.get("changes"), Mapping):
        return "invalid context"
    ch = ctx["changes"]
    if not (_is_int(ch.get("move_15m")) and _is_int(ch.get("move_60m"))):
        return "invalid context changes"
    return None if _in_win(ctx.get("finished_ms"), close_ms, at_ms, now_ms) else "context time violation"


def _chk_vote(v, close_ms, at_ms, now_ms):
    if not isinstance(v, Mapping):
        return "invalid vote shape"
    if ("error" in v or "late" in v or v.get("reason") in
            ("UNAVAILABLE", "EXPIRED", "MISSING_CONTEXT", "NO_FEATURES", "MISSING_TRIGGER", "TRIGGER_HISTORY")
            or any(key in v for key in ("order", "side", "quantity", "price", "direction", "size"))):
        return "vote error"
    if v.get("verdict") not in ("PASS", "SKIP"):
        return "unknown verdict"
    if not isinstance(v.get("reason"), str) or not v["reason"].strip():
        return "invalid vote reason"
    return None if _in_win(v.get("finished_ms"), close_ms, at_ms, now_ms) else "vote time violation"


def _bar_stats(facts):
    sgn = 1 if facts["side"] == "BUY" else -1
    b0, _, b2 = facts["bars"]
    snet, slast = (b2["close"] - b0["open"]) * sgn, (b2["close"] - b2["open"]) * sgn
    pro_b = sum(1 for b in facts["bars"] if (b["close"] - b["open"]) * sgn > 0)
    opp_b = sum(1 for b in facts["bars"] if (b["close"] - b["open"]) * sgn < 0)
    adv_w = (b2["high"] - max(b2["open"], b2["close"])) if sgn == 1 else (min(b2["open"], b2["close"]) - b2["low"])
    return sgn, snet, slast, pro_b, opp_b, adv_w


def _arm_g(review, facts, close_ms, at_ms, now_ms):
    reqs = ("context", "gemma", "bonsai")
    if any(review.get(k) is None for k in reqs):
        for k in ("gemma", "bonsai"):
            if review.get(k) is not None and _chk_vote(review[k], close_ms, at_ms, now_ms):
                return _res("SKIP", "INVALID_VOTE", "Invalid partial review", now_ms)
        return None
    if err := _chk_ctx(review["context"], close_ms, at_ms, now_ms):
        return _res("SKIP", "INVALID_CONTEXT", err, now_ms)
    for k in ("gemma", "bonsai"):
        if err := _chk_vote(review[k], close_ms, at_ms, now_ms):
            return _res("SKIP", "INVALID_VOTE", f"{k}: {err}", now_ms)
    sgn, snet, slast, pro_b, opp_b, adv_w = _bar_stats(facts)
    ch = review["context"]["changes"]
    m15_s, m60_s = ch["move_15m"] * sgn, ch["move_60m"] * sgn
    pro, con = [], []
    if snet:
        (pro if snet > 0 else con).append("net")
    if slast:
        (pro if slast > 0 else con).append("last")
    if opp_b >= 2:
        con.append(f"bars{opp_b}")
    elif pro_b >= 2:
        pro.append(f"bars{pro_b}")
    if adv_w > abs(slast) and adv_w > 0:
        con.append("wick")
    if m15_s > 0 and m60_s > 0:
        pro.append("ctx")
    elif m15_s < 0 or m60_s < 0:
        con.append("ctx")
    gv, bv = review["gemma"]["verdict"], review["bonsai"]["verdict"]
    (pro if gv == "PASS" else con).append("gemma")
    (pro if bv == "PASS" else con).append("bonsai")
    bull, bear = (pro, con) if sgn == 1 else (con, pro)
    detail = f"{facts['side']} bull({len(bull)}):{','.join(bull) or 'none'} vs bear({len(bear)}):{','.join(bear) or 'none'}"
    if gv == "PASS" and bv == "PASS" and len(pro) > len(con) and snet > 0:
        return _res("PASS", "DEBATE_PASS", detail, now_ms)
    if gv == "SKIP" and bv == "SKIP":
        return _res("SKIP", "DEBATE_LLM_SKIP", detail, now_ms)
    if gv != bv:
        return _res("SKIP", "DEBATE_LLM_SPLIT", detail, now_ms)
    return _res("SKIP", "DEBATE_COUNTEREVIDENCE", detail, now_ms)


def _arm_k(review, facts, close_ms, at_ms, now_ms):
    if "context" not in review or review["context"] is None:
        return None
    if err := _chk_ctx(review["context"], close_ms, at_ms, now_ms):
        return _res("SKIP", "INVALID_CONTEXT", err, now_ms)
    sgn, snet, slast, *_ = _bar_stats(facts)
    ch = review["context"]["changes"]
    m15_s, m60_s = ch["move_15m"] * sgn, ch["move_60m"] * sgn
    if m15_s > 0 and m60_s > 0 and snet > 0 and slast > 0:
        regime, who = "TREND", "ml"
    elif m60_s < 0 and m15_s > 0 and snet > 0 and slast > 0:
        regime, who = "REVERSAL", "quant"
    else:
        return _res("SKIP", "REGIME_UNCERTAIN", f"m15={m15_s} m60={m60_s} net={snet} last={slast}", now_ms)
    if who not in review or review[who] is None:
        return None
    if err := _chk_vote(review[who], close_ms, at_ms, now_ms):
        return _res("SKIP", "INVALID_VOTE", f"{who}: {err}", now_ms)
    v = review[who]
    return _res(v["verdict"], f"REGIME_{regime}_{v['verdict']}", f"{regime} via {who}: {v['reason']}", now_ms)


def _arm_l(review, close_ms, at_ms, now_ms, weights):
    errs = [f"{k}:{e}" for k in VOTERS if review.get(k) is not None and (e := _chk_vote(review[k], close_ms, at_ms, now_ms))]
    if errs:
        return _res("SKIP", "ENSEMBLE_VOTE_ERROR", f"unavailable/error {','.join(errs)}", now_ms)
    if any(k not in review or review[k] is None for k in VOTERS):
        return None
    weights = {k: Fraction(str(weights[k])) for k in VOTERS}
    total_w = sum(weights.values())
    yes = [k for k in VOTERS if review[k]["verdict"] == "PASS"]
    no = [k for k in VOTERS if review[k]["verdict"] == "SKIP"]
    pass_w = sum(weights[k] for k in yes)
    maj = pass_w * 3 >= total_w * 2
    ratio = float(pass_w / total_w)
    if maj and len(yes) >= 2:
        return _res("PASS", "ENSEMBLE_PASS", f"pass {len(yes)}/4 ({','.join(yes)}) share={ratio:.3f}", now_ms)
    if maj:
        return _res("SKIP", "ENSEMBLE_QUORUM_FAIL", f"need >=2 approvals, got {','.join(yes)} share={ratio:.3f}", now_ms)
    return _res("SKIP", "ENSEMBLE_MAJORITY_SKIP", f"skip {len(no)}/4 ({','.join(no)}) share={ratio:.3f}", now_ms)


def decide(arm, review, *, now_ms, risk, weights):
    if not _is_int(now_ms):
        return _res("SKIP", "INVALID_TIME", "now_ms must be int epoch ms", 0)
    if not isinstance(arm, str) or arm not in ARMS:
        return _res("SKIP", "UNKNOWN_ARM", f"unknown arm {arm!r}", now_ms)
    if not isinstance(review, Mapping) or not _is_int(review.get("at")):
        return _res("SKIP", "INVALID_REVIEW", "review must be mapping with int at", now_ms)
    if err := (_chk_facts(review.get("facts")) or _chk_risk(risk) or _chk_weights(weights)):
        return _res("SKIP", "INVALID_INPUT", err, now_ms)
    facts, at_ms = review["facts"], review["at"]
    close_ms = facts["close_ms"]
    if not (close_ms <= at_ms <= now_ms):
        return _res("SKIP", "CAUSAL_VIOLATION", f"bad close={close_ms} at={at_ms} now={now_ms}", now_ms)
    if now_ms >= close_ms + WINDOW_MS:
        return _res("SKIP", "EXPIRED", f"window closed at {close_ms + WINDOW_MS}", now_ms)
    if arm == "J":
        holds = risk["open"] + risk["pending"]
        if risk["unpriced"]:
            return _res("SKIP", "RISK_UNPRICED", "unpriced exposure blocks setup", now_ms)
        if holds >= MAX_HOLDS:
            return _res("SKIP", "RISK_MAX_HOLDS", f"holds {holds} >= {MAX_HOLDS}", now_ms)
        if risk["gross_risk_bps"] >= MAX_GROSS_BPS:
            return _res("SKIP", "RISK_GROSS_LIMIT", f"gross_risk_bps {risk['gross_risk_bps']} >= {MAX_GROSS_BPS}", now_ms)
        if facts["spread"] > MAX_SPREAD:
            return _res("SKIP", "RISK_COST_HIGH", f"spread {facts['spread']} > {MAX_SPREAD}", now_ms)
        return _res("PASS", "RISK_PASS", f"holds={holds}/{MAX_HOLDS} gross={risk['gross_risk_bps']} spread={facts['spread']}", now_ms)
    if arm == "G":
        return _arm_g(review, facts, close_ms, at_ms, now_ms)
    if arm == "K":
        return _arm_k(review, facts, close_ms, at_ms, now_ms)
    if arm == "L":
        return _arm_l(review, close_ms, at_ms, now_ms, weights)
    reqs = ("quant",) if arm == "H" else ("ml", "gemma", "bonsai")
    for k in reqs:
        if review.get(k) is not None and (err := _chk_vote(review[k], close_ms, at_ms, now_ms)):
            return _res("SKIP", "INVALID_VOTE", f"{k}: {err}", now_ms)
    if any(k not in review or review[k] is None for k in reqs):
        return None
    if arm == "H":
        v = review["quant"]
        return _res(v["verdict"], f"QUANT_{v['verdict']}", f"quant: {v['reason']}", now_ms)
    bad = [k for k in reqs if review[k]["verdict"] != "PASS"]
    return _res("PASS", "ML_LLM_PASS", "ml,gemma,bonsai all PASS", now_ms) if not bad else _res("SKIP", "ML_LLM_SKIP", f"skipped by {','.join(bad)}", now_ms)
