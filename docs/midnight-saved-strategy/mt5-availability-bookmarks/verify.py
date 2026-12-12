from pathlib import Path
import json
root=Path(__file__).resolve().parent
read=lambda name:json.loads((root/name).read_bytes())
before=read("availability-before.json")["cases"]
after=read("availability-after.json")["cases"]
assert len(before)==len(after)==3
for old,new in zip(before,after,strict=True):
 assert old["partition"]["id"]==new["partition"]["id"] and old["replay"]==new["replay"]
 expected=[9,9,10] if new["delay"] else [10]
 for size,row in zip(expected,new["records"],strict=True):
  bars=row["prompt"]["prompt"]["lanes"][0]["bars"]
  assert len(bars)==size and row["assessed"]["prompt"]==row["prompt"]["prompt"]
  assert bars[-1]["availability_basis"]==("ARCHIVE_SUPPLIED" if new["delay"] else "MODELED_NOMINAL_CLOSE")
  if new["delay"] and size==10:
   assert bars[-1]["available_at"]==row["cutoff"]
 assert len(new["fresh_after_restart"]["prompt"]["lanes"][0]["bars"])==(9 if new["delay"] else 10)
 assert len(new["immutable_steps_after_restart"])==len(expected)
 if new["delay"]:
  assert [len(r["prompt"]["prompt"]["lanes"][0]["bars"]) for r in old["records"]]==[10,10,10]
books=read("bookmarks-after.json")["cases"]
assert len(books)==2
for case in books:
 assert "15:50" in " ".join(case["list"]) and "15:51" in " ".join(case["list"])
 for i,row in enumerate(case["rows"]):
  assert row["checkpoint"]["position"]==10
  assert row["checkpoint"]["selected"]["time"]==(1796818800 if case["source"]=="MT5_SAVED" else 1796811600)+i*60
 if case["source"]=="MT5_SAVED":
  real=[b for b in case["migrated"] if b["id"]!="unavailable-session"]
  assert sorted(b["utc_time"] for b in real)==[1796811600,1796811660]
  assert "UTC unverified" in " ".join(case["list"])
  assert case["companion"]["utc_time"]==1796812200
assert len(read("availability-browser.json"))==3
assert len(read("replay-controls.json"))>=4
print("PASS: delayed eligibility, exact assessments, selected bookmark clocks and legacy migration")
