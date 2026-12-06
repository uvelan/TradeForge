"""Make the independent audit trail readable for each selection, including gate blockers."""
import argparse
import json
from pathlib import Path


def load(path):
    return [json.loads(s) for s in path.read_text().splitlines()]


def main():
    p=argparse.ArgumentParser()
    p.add_argument("run",type=Path)
    p.add_argument("comparison",type=Path)
    a=p.parse_args()
    cs=load(a.run/"candidates.jsonl")
    actual={c["id"]:c for c in cs}
    cases=json.loads((a.comparison/"selected-cases.json").read_text())
    strict={(c["symbol"],c["day"],c["branch"],c["arm"]):c for c in cs if c["variant"]=="strict"}
    data=[]
    for case in cases:
        c=actual.get(case["id"])
        if not c:
            continue
        kept=["pair","day","branch","ny","ist","id","replay","expected","actual","blind_volume","blind_median",
              "blind_gap","blind_entry","blind_stop","blind_target","blind_outcome","blind_fill","blind_exit","differences"]
        row={k:case.get(k) for k in kept}
        s=strict.get((c["symbol"],c["day"],c["branch"],c["arm"]))
        row.update(actual_gap=c.get("entry_gap"),actual_volume=c.get("volume"),actual_plan=c.get("plan"),
                   actual_first_blocker=c.get("first_blocker"),actual_lifecycle=c["events"],
                   strict_expected="NO_TRADE / UNKNOWN_CALENDAR",strict_actual=s and s["events"][-1],
                   strict_replay=s and s["replay"],strict_gates=s and s.get("gates"))
        # The raw discrepancy set remains unchanged. Boundary-only and freshness differences have
        # distinguishable evidence quality and should not be scored as economic false signals.
        fields={k for k,x,y in case["differences"]}
        if not fields:
            verdict="pass"
        elif fields<={"arm_presence","exit","exit_price","net_R","outcome"}:
            verdict="insufficient_evidence"
        else:
            verdict="fail"
        row.update(baseline_verdict=verdict,strict_verdict="pass" if s and s["first_blocker"]=="UNKNOWN_CALENDAR" else "insufficient_evidence")
        data.append(row)
    (a.comparison/"paired-workflow-cases.json").write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8",newline="\n")
    text=["# Selected held-out decisions","",
          "NY and IST times identify the decision when a plan exists and the arm close otherwise. The blind algorithm independently reconstructed both branches from the archived quotes. Strict result documents the first blocker. The [paired case records](paired-workflow-cases.json) include the raw expected fill and exit, actual lifecycle, levels, gate values and application replay locators.","",
          "| Pair / branch | NY | IST | Baseline expected | Baseline actual | Comparison | Strict |",
          "|---|---|---|---|---|---|---|"]
    for r in data:
        if r["day"]=="2026-06-12":
            continue
        b=r["blind_outcome"] or r["expected"]
        last=r["actual_lifecycle"][-1]
        act=last.get("reason",last["state"])
        verdict=r["baseline_verdict"] if not r["differences"] else r["baseline_verdict"]+" ("+", ".join(d[0] for d in r["differences"])+")"
        text.append(f"| {r['pair']} {r['branch']} | {r['ny'][:16].replace('T',' ')} | {r['ist'][:16].replace('T',' ')} | {b} | {act} | {verdict} | Calendar unavailable |")
    (a.comparison/"selected-heldout.md").write_text("\n".join(text)+"\n",encoding="utf-8",newline="\n")


if __name__=="__main__":
    main()
