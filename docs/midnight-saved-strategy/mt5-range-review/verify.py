from pathlib import Path
import json
from datetime import datetime
root=Path(__file__).resolve().parent
read=lambda name:json.loads((root/name).read_bytes())
before,after=read("selection-before.json"),read("selection-after.json")
assert before["revision"]=="e61cd85a552d6fac8f97a35cc15b4bfb0f11b1b1"
for old,new in zip(before["cases"],after["cases"],strict=True):
 assert old["partition"]["id"]==new["partition"]["id"]
 assert old["selected"]==new["selected"] and old["session"]==new["session"]
 expected=[b["time"] for b in new["selected"]]
 assert [b["time"] for b in new["prompt"]["prompt"]["lanes"][0]["bars"]]==expected
 assert new["assessment"]["phase"]=="ASSESSED" and new["review_steps"]==1
 assert new["restart_prompt_hash"]==new["prompt"]["prompt_hash"]
 assert len(old["prompt"]["prompt"]["lanes"][0]["bars"])==(10 if old["rows"]==10 else old["offset"])
terminal=read("terminal-after.json")["records"]
assert len(terminal)==3
for item in terminal:
 utc=int(datetime.fromisoformat(item["cutoff"]).timestamp())
 assert item["page_errors"]==[]
 assert int(datetime.fromisoformat(item["manifest"]["knowledge_cutoff_utc"]).timestamp())==utc
 assert item["snapshot"]["cutoff"]==utc
 assert item["snapshot"]["chart_cutoff_native"]==utc+(10800 if item["kind"]=="summer" else 7200)
 assert item["checkpoint"]["position"]==10
for item in read("position-api-after.json"):
 assert len(item["session"]["market"]["candles"])==10
 assert item["session"]["market"]["replay_cutoffs"][-2:]==[1796819400,1796819460]
 assert item["session"]["market"]["replay_cutoffs_utc"][-2:]==[1796812200,1796812260]
assert read("terminal-before.json")["error"]
print("PASS: terminal position clocks, complete selected lanes, assessment counts and restart hashes")
