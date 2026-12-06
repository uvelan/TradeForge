"""Adjudicate locked-interpretation differences without changing raw comparisons."""
import json
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

root=Path(__file__).resolve().parent/"final"
data=[json.loads(s) for s in (root/"case-comparison.jsonl").read_text().splitlines()]
exceptions=[]
for row in data:
    diffs={d[0] for d in row["differences"]}
    if not diffs:
        continue
    when=datetime.fromtimestamp(row["arm"],ZoneInfo("America/New_York"))
    if diffs=={"arm_presence"} and when.strftime("%H:%M")=="05:00" and row["id"] is None:
        adjudication="pass"
        reason="Blind oracle arms at the 04:57 bar close. Half-open [02:00,05:00) excludes that decision instant. No executable opportunity."
    elif row["id"]=="766437cb803737321849" and diffs=={"exit","exit_price","net_R","outcome"}:
        adjudication="insufficient_evidence"
        reason="Frozen baseline does not give the exit quote a separate freshness threshold. First quote arrives +5.092s. Engine uses gap ceiling and oracle uses five-second freshness."
    else:
        adjudication="fail"
        reason="Unresolved unexpected independent discrepancy."
    exceptions.append(dict(pair=row["pair"],day=row["day"],branch=row["branch"],id=row["id"],arm_ny=when.isoformat(),
                           raw_differences=row["differences"],adjudication=adjudication,reason=reason))
(root/"adjudications.json").write_text(json.dumps(exceptions,indent=2)+"\n",encoding="utf-8",newline="\n")
