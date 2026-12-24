# scripts/overnight_discovery.py
from fractions import Fraction

PAIRS = ("EURUSD", "GBPUSD", "AUDUSD", "NZDUSD")
STRESS_CENTS, MIN_TR, MIN_VA, MIN_TE, MIN_CTR, MIN_CVA = 2, 6, 3, 3, 4, 2
_BK = ("open", "high", "low", "close")
_sgn = lambda s: 1 if s == "BUY" else -1
_imp = lambda b, s: b["high"] > b["low"] and 2 * s * (b["close"] - b["open"]) >= b["high"] - b["low"]
_cont = lambda bs, s: _imp(bs[1], s) and s * (bs[2]["close"] - bs[2]["open"]) > 0
CANDIDATES = (
    ("baseline", lambda e: True),
    ("width_ge_2spread", lambda e: e[7] - e[6] >= 2 * e[8]),
    ("strong_oriented_impulse", lambda e: _imp(e[9][2], _sgn(e[5]))),
    ("continuation_after_impulse", lambda e: _cont(e[9], _sgn(e[5]))),
    ("cost_ceiling", lambda e: e[7] > e[6] and 4 * e[8] <= e[7] - e[6]),
)

def _ok_bar(b: object) -> bool:
    return (isinstance(b, dict) and all(type(b.get(k)) is int for k in _BK)
            and b["high"] >= max(b["open"], b["close"], b["low"])
            and b["low"] <= min(b["open"], b["close"], b["high"]))

def _metrics(eps: list, pred) -> dict:
    total, kept = len(eps), [e for e in eps if pred(e)]
    n, raw = len(kept), sum(e[3] for e in kept)
    stress = raw - n * STRESS_CENTS
    return {"total": total, "kept": n, "skipped": total - n,
            "skip_rate": round((total - n) / total, 6) if total else 0.0,
            "raw_net_cents": raw, "stress_net_cents": stress,
            "mean_raw_cents": round(raw / n, 6) if n else None,
            "mean_stress_cents": round(stress / n, 6) if n else None,
            "win_rate": round(sum(1 for e in kept if e[3] > 0) / n, 6) if n else None}

def _empty(cutoff_ms: int, counts: dict, reason: str) -> dict:
    return {"status": "insufficient", "order_authority": False, "diagnostic_only": True,
            "selected": None, "frozen_at_ms": cutoff_ms, "extra_cost_cents": STRESS_CENTS,
            "reason": reason, "counts": counts, "candidates": {}, "holdout": None, "by_pair": {}}

def discover(rows, cutoff_ms: int) -> dict:
    if type(cutoff_ms) is not int:
        raise ValueError("cutoff_ms must be int")
    eligible, seen, ignored_future, ignored_invalid = [], set(), 0, 0
    for r in rows:
        cm = r.get("closed_ms") if isinstance(r, dict) else None
        if type(cm) is not int:
            ignored_invalid += 1; continue
        if cm >= cutoff_ms:
            ignored_future += 1; continue
        ref, at, net, f = r.get("ref"), r.get("at"), r.get("net"), r.get("facts")
        if (not isinstance(ref, str) or not ref or ref in seen or type(at) is not int
                or type(net) is not int or cm < at or not isinstance(f, dict)):
            ignored_invalid += 1; continue
        sym, side, lo, hi, sp, bars = f.get("symbol"), f.get("side"), f.get("low"), f.get("high"), f.get("spread"), f.get("bars")
        if (sym not in PAIRS or side not in ("BUY", "SELL") or not all(type(x) is int for x in (lo, hi, sp))
                or sp < 0 or hi < lo or not isinstance(bars, list) or len(bars) != 3 or not all(_ok_bar(b) for b in bars)):
            ignored_invalid += 1; continue
        seen.add(ref)
        eligible.append((at, ref, cm, net, sym, side, lo, hi, sp, bars))
    eligible.sort(key=lambda e: (e[0], e[1]))
    groups: list[list] = []
    for e in eligible:
        groups[-1].append(e) if (groups and groups[-1][0][0] == e[0]) else groups.append([e])
    counts = {"eligible": len(eligible), "ignored_future": ignored_future, "ignored_invalid": ignored_invalid,
              "train": 0, "val": 0, "holdout": 0, "purged_train": 0, "purged_val": 0}
    if len(groups) < 3:
        return _empty(cutoff_ms, counts, "insufficient_groups")
    i1 = len(groups) // 2
    i2 = i1 + (len(groups) - i1) // 2
    val_start, test_start = groups[i1][0][0], groups[i2][0][0]
    tr_raw = [e for g in groups[:i1] for e in g]
    va_raw = [e for g in groups[i1:i2] for e in g]
    test = [e for g in groups[i2:] for e in g]
    train = [e for e in tr_raw if e[2] < val_start]
    val = [e for e in va_raw if e[2] < test_start]
    counts.update(train=len(train), val=len(val), holdout=len(test),
                  purged_train=len(tr_raw) - len(train), purged_val=len(va_raw) - len(val))
    if len(train) < MIN_TR or len(val) < MIN_VA or len(test) < MIN_TE:
        return _empty(cutoff_ms, counts, "insufficient_split_samples")
    cand_map, cands, ranked = dict(CANDIDATES), {}, []
    for idx, (name, pred) in enumerate(CANDIDATES):
        tr_m, va_m = _metrics(train, pred), _metrics(val, pred)
        ok = tr_m["kept"] >= MIN_CTR and va_m["kept"] >= MIN_CVA
        cands[name] = {"eligible": ok, "train": tr_m, "val": va_m}
        if ok:
            tr_avg = Fraction(tr_m["stress_net_cents"], tr_m["kept"])
            va_avg = Fraction(va_m["stress_net_cents"], va_m["kept"])
            both_pos = int(tr_m["stress_net_cents"] > 0 and va_m["stress_net_cents"] > 0)
            ranked.append(((both_pos, min(tr_avg, va_avg), tr_avg + va_avg, -idx), name))
    if not ranked:
        return _empty(cutoff_ms, counts, "no_eligible_candidate")
    sel = max(ranked, key=lambda x: x[0])[1]
    bp, sp_pred = cand_map["baseline"], cand_map[sel]
    return {"status": "ok", "order_authority": False, "diagnostic_only": True,
            "selected": sel, "frozen_at_ms": cutoff_ms, "extra_cost_cents": STRESS_CENTS,
            "reason": None, "counts": counts, "candidates": cands,
            "holdout": {"baseline": _metrics(test, bp), "selected": _metrics(test, sp_pred)},
            "by_pair": {p: {"baseline": _metrics([e for e in test if e[4] == p], bp),
                            "selected": _metrics([e for e in test if e[4] == p], sp_pred)} for p in PAIRS}}
