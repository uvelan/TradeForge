"""Directional FX decisions, including cost-aware protection on repeated proposals."""
from .agent_replay import HORIZON

NAME = "Forex"
KEY = "FX"
REVIEW = ("exhaustion","whipsaw","room_in_costs","limited_room")
FX_PROMPT = """ For forex, prefer SKIP if exhaustion or whipsaw is true. Be wary of a late breakout.
If the risk of a reversal is elevated, QUICK is the more conservative exit."""



def targets(proof, unit):
    fee, minimum = proof["estimate"], proof["minimum_net"]
    quick = fee + min(minimum,(proof["expected_net"]+1)//2)
    wider = max(fee+minimum+unit,proof["gross_target"])
    if "recent_decline" in proof:
        wider = fee + minimum
    return {"QUICK":quick,"RANGE":wider}


def measure(facts, proof, targets, windows, bars, i, unit):
    cost = max(unit,proof["estimate"])
    sign = 1 if facts["side"] == "BUY" else -1
    moves = [sign*(b[4]-b[1])*unit for b in bars[i-4:i+1]]
    # A recent range is a reference for extension, never a price ceiling.
    room = (proof["typical_range"]-proof["impulse"])*unit
    facts.update(exhaustion=10*proof["impulse"] >= 9*proof["typical_range"],
                 whipsaw=min(moves[:-1]) <= -2*cost and moves[-1] >= 2*cost,
                 room_in_costs=round(room/cost,3),
                 limited_room=room < proof["estimate"] and 2*proof["clearance"] < 3*proof["estimate"])
    if "recent_decline" in proof:
        facts["recent_same_side_decline"] = True


def instructions(common,facts):
    prompt = common + FX_PROMPT
    if facts.get("limited_room"):
        prompt += " The remaining typical 5m range is less than one round trip and breakout clearance is narrow. Prefer SKIP if costs leave little room."
    if facts["side"] == "SELL":
        prompt += " This is a short setup. Positive values favor falling prices."
    if facts.get("recent_same_side_decline"):
        prompt += " A recent same-direction signal was declined. Range is capped at the minimum cost-adjusted objective; assess the new evidence independently."
    return prompt
