"""Opt-in rules for a separately pinned candidate. Source reviewer votes stay immutable."""
from scripts import overnight_model as model, overnight_policies as rules


def quant(frozen, row):
    vote = model.vote(frozen["model"], row, row["at"])
    if "candidate" in frozen and "score" in vote:
        cut = frozen["model"]["study_threshold"]
        yes = vote["score"] >= cut
        vote.update(verdict="PASS" if yes else "SKIP", reason="QUANT_PASS" if yes else "QUANT_BELOW",
                    detail=f"Paper probability {vote['score']:.3f} against {cut:.3f}.")
    return vote


def inputs(arm, row, frozen):
    cfg = frozen.get("candidate")
    v = row.get("ml")
    if not cfg or not v or arm not in "BCDIKL":
        return row
    # Only change scored decisions. Preserve all cost, risk and availability vetoes.
    if v.get("verdict") == "SKIP" and v.get("reason") != "BELOW_CUTOFF":
        return row
    score = v.get("score")
    if (type(score) not in (int, float) or not -float("inf") < score < float("inf")
            or "error" in v or "late" in v
            or (v.get("verdict"), v.get("reason")) not in (("PASS", "ABOVE_CUTOFF"), ("SKIP", "BELOW_CUTOFF"))):
        return dict(row, ml=dict(v, verdict="SKIP", reason="UNAVAILABLE", error="INVALID_SCORE",
                                 detail="No valid scored decision."))
    cut = cfg["cutoffs"].get(arm, cfg["cutoffs"]["B"])
    yes = v["score"] >= cut
    return dict(row, ml=dict(v, cutoff=cut, verdict="PASS" if yes else "SKIP",
                             reason="ABOVE_CUTOFF" if yes else "BELOW_CUTOFF",
                             detail=f"Paper score {v['score']:+.5f}R against {cut:+.5f}R."))


def decide(arm, row, frozen, at, risk):
    view = inputs(arm, row, frozen)
    vote = rules.decide(arm, view, now_ms=at, risk=risk, weights=frozen["weights"])
    if arm == "K" and "candidate" in frozen and vote and vote["verdict"] == "PASS":
        m, n = frozen["candidate"]["k_min_moves"]
        ch = row["context"]["changes"]
        direction = 1 if row["facts"]["side"] == "BUY" else -1
        if ch["move_15m"] * direction <= m or abs(ch["move_60m"]) <= n:
            return dict(vote, verdict="SKIP", reason="REGIME_UNCERTAIN", detail="Below fitted movement thresholds.")
    return vote
