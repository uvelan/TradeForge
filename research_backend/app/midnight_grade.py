"""Process measurements are determined at decision time and exclude realized P&L."""
def grade(case):
    stages={key:"SKIPPED" for key in ("tradability","context","hypothesis","sweep","reaction","mss","volume","displacement","entry_gap","plan","size","management")}
    strict=case["variant"]!="baseline"
    events=case["events"]
    reasons=[e["reason"] for e in events if "reason" in e]
    gates=case.get("gates",{})
    stages["tradability"]=next((gates[k] for k in ("calendar","spread") if gates.get(k) not in (None,"PASS","SKIPPED")),"PASS") if strict else "NOT_REQUIRED"
    if not strict or stages["tradability"]=="PASS":
        stages["context"]="PASS"
        stages["hypothesis"]=gates.get("bias","NOT_REQUIRED")
        stages["sweep"]=gates.get("sweep","NOT_REQUIRED")
        stages["reaction"]=gates.get("reaction","NOT_REQUIRED")
    if any(e["state"]=="armed" for e in events):
        stages["mss"]="PASS" if case.get("mss") else "AWAITING_OR_NO_CLOSE_BREAK"
    if v:=case.get("volume"):
        stages["volume"]="PASS" if v["passed"] else ("UNKNOWN" if v["median"] is None else "FAIL")
    if dis:=case.get("impulse"):
        stages["displacement"]="PASS" if dis["passed"] else "FAIL"
    if case.get("entry_gap"):
        stages["entry_gap"]="PASS"
    elif "NO_BOUND_3M_GAP" in reasons:
        stages["entry_gap"]="FAIL"
    if case.get("plan"):
        passed=any(e["state"]=="qualified" for e in events)
        # Separate plan geometry from permission to place an order.
        stages["plan"]=gates.get("plan", "PASS" if passed else "FAIL")
        stages["size"]=("PASS" if passed else "NOT_ADMITTED") if strict else "UNIT_INITIAL_RISK"
        if passed:
            stages["management"]="FROZEN_STOP_TARGET_TIME_POLICY"
    return stages
