"""Compare the sealed numerical oracle with matched HTTP responses."""
from datetime import datetime
import gzip
import json
from pathlib import Path

out = Path(__file__).resolve().parent
expected = json.loads((out.parent/"analyst/numerical-expectations.json").read_text())
observed = {case:{} for case in expected}
with gzip.open(out.parent/"chart/engine-observations.jsonl.gz","rt") as stream:
    for line in stream:
        row=json.loads(line)
        if row["case"] in expected:
            observed[row["case"]][row["cutoff"]]=row["response"]["results"][0]
supplement=out/"swing-retest.json"
if supplement.exists():
    for row in json.loads(supplement.read_text()):
        observed[row["case"]][row["cutoff"]]=row["response"]["results"][0]

counts={}
differences=[]
records=[]
for case,series in expected.items():
    counts[case]={"pass":0,"fail":0,"missing_exact_cutoff":0}
    for label,points in series.items():
        for exp in points:
            epoch=lambda name: int(datetime.fromisoformat(exp[name]).timestamp())
            cutoff,opened,anchor=map(epoch,("closed_by_utc","open_utc","anchor_utc"))
            current=observed[case].get(cutoff)
            if current is None:
                counts[case]["missing_exact_cutoff"]+=1
                records.append(dict(case=case,series=label,cutoff=cutoff,expected=exp,status="missing exact cutoff"))
                continue
            actual=next((v for v in current["series"][label] if v["time"]==opened),None)
            val=exp["value"]
            ok=(actual is None) if val is None else (actual is not None and abs(actual["value"]-float(val))<=1e-8
                and actual["available_at"]==cutoff and actual.get("pivot_time",opened)==anchor)
            record=dict(case=case,series=label,cutoff=cutoff,expected=exp,actual=actual,status="pass" if ok else "fail")
            counts[case][record["status"]]+=1
            if not ok:
                differences.append(record)
            records.append(record)
(out/"numerical-cells.jsonl").write_text("".join(json.dumps(x)+"\n" for x in records))
(out/"numerical-summary.json").write_text(json.dumps(dict(cases=counts,differences=differences),indent=2))
print({key:sum(r[key] for r in counts.values()) for key in next(iter(counts.values()))})
