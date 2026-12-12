import json
from pathlib import Path
from datetime import datetime
root=Path(__file__).resolve().parent
read=lambda name:json.loads((root/name).read_bytes())
old,new=read("quick-before.json"),read("quick-after.json")
assert len(old["plans"])==1 and len(old["snapshots"])==1
assert old["snapshots"][0]["http"]==409
assert old["snapshots"][0]["request"]["cutoff"]==1796812200
assert datetime.fromisoformat(old["plans"][0]["payload"]["knowledge_cutoff_utc"]).timestamp()==1796812200
assert len(new["plans"])==2 and new["snapshots"][0]["http"]==201
for case in new["plans"]:
 assert case["session"]["id"]==old["plans"][0]["session"]["id"]
 assert case["states"][0].startswith("9 / 10")
 assert case["states"][1].startswith("10 / 10")
 assert case["bookmark"]["utc_time"]==1796812140 and case["bookmark"]["cutoff"]==1796819460
 for value in [case["draft"]["knowledge_cutoff_utc"],case["payload"]["knowledge_cutoff_utc"],
               case["reopened"]["versions"][0]["plan"]["knowledge_cutoff_utc"],case["manifest"]["knowledge_cutoff_utc"]]:
  assert datetime.fromisoformat(value).timestamp()==1796812260
 if case["attach"]:
  assert case["snapshot"]["http"]==201 and case["snapshot"]["readback"]["cutoff"]==1796812260
assert len(read("playback-before.json")["states"])>=3
cases=read("playback-after.json")["cases"]
assert len(cases)==3
for case in cases:
 states={s["label"]:s for s in case["states"]}
 expected=[b["time"] for b in case["partition"]["bars"]]
 assert states["initial"]["output"]==states["final after rewind"]["output"]
 assert states["initial"]["plotted"]==states["final after rewind"]["plotted"]
 assert states["10:28"]["plotted"][0]==expected[:8]
 assert states["10:30"]["plotted"][0]==(expected[:8] if case["equal"] else expected[:8]+expected[9:])
 assert states["final"]["plotted"][0]==expected
 for s in case["states"]:
  assert s["review_steps"]==0
  if case["companion"]:
   assert len(s["plotted"])==2
 assert case["assessed"]["prompt"]==case["review"]["prompt"] and case["assessed"]["phase"]=="ASSESSED"
print("PASS: quick decisions use receipts and blind playback shares chronological cutoffs")
