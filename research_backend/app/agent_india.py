"""Five-frame decision policy for long-only Indian equity simulations."""
from .agent_replay import INDIA_HORIZON

NAME = "India"
KEY = "INDIA"
HORIZON = INDIA_HORIZON
REVIEW = ("quick_before_stop","stop_before_quick","last_bar_drove_move","fragile_entry",
          "sector_edge_costs","thin_breakout","relative_volume","sector_excess_bps")
CASH_PROMPT = """ For Indian stocks weigh relative volume and sector leadership. Prefer QUICK if estimated gross is
below the wider target and prior range hits are inconsistent. Decline weak participation."""

def targets(proof, unit):
    quick = proof["estimate"] + proof["minimum_net"]
    return {"QUICK":quick, "RANGE":max(quick+unit,proof["gross_target"],quick*2)}


def measure(facts, proof, targets, windows, bars, i, unit):
    # Each window simulates one long. A later recovery cannot undo a stop.
    wins = stops = 0
    risk = max(unit,proof["estimate"])
    for moves in windows:
        for move in moves:
            if move <= -risk:
                stops += 1
                break
            if move >= targets["QUICK"]:
                wins += 1
                break
    facts.update(quick_before_stop=wins,stop_before_quick=stops,
                 last_bar_drove_move=bars[i][4]-bars[i][1] >= proof["impulse"],
                 fragile_entry=stops >= 3 and facts["quick_hits"] <= 2)
    if "rvol" in proof:
        # Price the relative return at the start of the same sector window.
        edge = bars[i-15][4]*unit*proof["excess_bps"]/10000
        facts.update(relative_volume=round(proof["rvol"],2),sector_excess_bps=round(proof["excess_bps"],2),
                     sector_edge_costs=round(edge/risk,3),
                     thin_breakout=proof["clearance"] < proof["estimate"] and edge < proof["estimate"])
    if facts["range_hits"] < 3 and targets["RANGE"] > proof["estimate"]+proof["expected_net"]:
        del targets["RANGE"]


def instructions(common, facts):
    prompt = common + CASH_PROMPT
    if facts.get("fragile_entry"):
        prompt = """Evaluate this high-risk historical stock setup. SKIP for weak evidence or QUICK for a
well-supported short-term continuation. The last four windows had more stop losses than successful
exits. Compare quick_before_stop with stop_before_quick. A fast final candle can mask poor follow-through.
Return JSON action and one factual reason under 150 characters. Do not assume a recovery."""
    if facts.get("thin_breakout"):
        prompt = """Assess a historical Indian equity breakout. Both the breakout distance and the stock's
15-minute lead over its sector are smaller than round-trip charges. Volume and sector direction passed.
Prefer SKIP when momentum is stretched and sector leadership cannot cover costs. Cite only measured facts.
Choose SKIP, QUICK or RANGE. Give one factual reason under 150 characters in JSON."""
    return prompt
