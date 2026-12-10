"""Verify the independent readbacks against explicit expected values."""
import json
from pathlib import Path

root=Path(__file__).parent
load=lambda name:json.loads((root/name).read_bytes())
before,after=load("before.json"),load("after.json")
fixture=json.loads((root/"../../mt5-time-review/independent/tradeforge-independent-legacy-61.json").read_bytes())
key=fixture["event_key"]
known=fixture["alert_recorded_at"]
assert before["event_search"]==after["event_search"]==["SMT_CONFIRMED"]
assert before["as_of"]["1"]==before["as_of"]["8"]==["SMT_CONFIRMED"]
assert after["as_of"]=={"1":[],"8":[],"9":["SMT_CONFIRMED"],"10":["SMT_CONFIRMED"]}
assert [p["writes"] for p in before["paper"]]==[1,1]
assert [(p["http"],p["writes"]) for p in after["paper"]]==[(409,0),(200,1)]
assert [(p["package_http"],p["package_writes"]) for p in after["decision_reviews"]]==[(422,0),(201,1),(201,1)]
s0,s1=after["snapshots"]
assert (s0["status"],s0["writes"])==(409,0) and (s1["status"],s1["writes"])==(201,1)
assert s1["read"]["signal_transition_at_utc"]==known-9 and s1["read"]["signal_knowledge_available_at_utc"]==known
assert before["snapshots"][1]["status"]==409
assert after["browser"]["snapshot_warning"]==0 and "10:30:09.000Z" in after["browser"]["snapshot"]
assert not after["decision_reviews"][0]["lanes"] and not after["decision_reviews"][0]["visible_reference"]
for d in after["decision_reviews"][1:]:
    assert d["visible_reference"]["event_key"]==key
    assert [(lane["size"],lane["sha256"]) for lane in d["lanes"]]==[(10,fixture["capture"][side]["sha256"]) for side in ("primary","comparison")]
    assert all(l["metadata"]["revision_available_at_utc"]==known and l["metadata"]["availability_basis"]=="CAPTURED_WITH_REVISION" for l in d["lanes"])
assert before["decision_reviews"][1]["detail"]=="Original candle pin unavailable"
assert after["decision_reviews"][1]["prompt_hash"]==after["assessment_after_restart"]["prompt_hash"]
assert after["assessment_after_restart"]["phase"]=="ASSESSED"

for kind in ("winter","summer","unknown","archive"):
    a=after["browser"] if kind=="winter" else load(f"after-{kind}.json")
    b=before["browser"] if kind=="winter" else load(f"before-{kind}.json")
    assert a["session_event"]==b["session_event"]==a["reopened"]["event"]
    assert a["session_id"]==b["session_id"]==a["reopened"]["id"]
    for step,i in (("ordinary",1),("confirmation",9),("reopened",9),("bookmarked",1)):
        assert a[step]["position"]==i
        assert a[step]["native"]==b[step]["native"]
        if kind=="unknown":
            assert "UTC unverified" in a[step]["banner"] and "broker time" in a[step]["output"]
        else:
            h="10:21:00" if i==1 else "10:29:00"
            close="10:22:00" if i==1 else "10:30:00"
            assert h in a[step]["banner"] and close in a[step]["output"]
            if kind!="archive":assert "10:30:09.000Z" in a[step]["banner"]
    bm=a["reopened"]["bookmarks"][1]
    assert ("UTC unverified" in bm) if kind=="unknown" else ("10:21:00" in bm)
    if kind=="winter":assert "12:29:00.000Z" in b["confirmation"]["banner"]
    if kind=="summer":assert "13:29:00.000Z" in b["confirmation"]["banner"]
    if kind=="archive":
        assert a["confirmation"]["banner"]==b["confirmation"]["banner"]
        assert [l["bars"] for l in a["extras"]["archive_lanes"]]==[10,10]
    if kind=="unknown":
        assert a["extras"]["8"]["post"]==409 and a["extras"]["9"]["post"]==201
        assert a["extras"]["9"]["transition_utc"] is None and a["extras"]["9"]["knowledge"]==a["expected_nominal"]+9
ctl=load("revision-controls.json")
assert ctl["as_of_correction"]["89"][0]["status"]=="SMT_CONFIRMED"
assert ctl["as_of_correction"]["90"][0]["status"]=="SMT_SOURCE_CORRECTED"
assert ctl["correction_snapshots"]["89"]["post"]==409
cs=ctl["correction_snapshots"]["90"]["fields"]
assert cs["cutoff"]==cs["signal_transition_at_utc"]==cs["signal_knowledge_available_at_utc"]
legacy=ctl["legacy_snapshot"]
assert legacy["original_metadata_matches"] and legacy["image_matches"] and legacy["clock"]=="LEGACY_UNVERIFIED"
hist=ctl["historical"]
assert all(e["unchanged_bytes"] for e in hist.values())
assert hist["trusted-alert"]["known"]["8"]==[] and hist["trusted-alert"]["known"]["9"][0]["status"]=="SMT_CONFIRMED"
assert all(v==[] for v in hist["missing-receipt"]["known"].values())
assert hist["delayed-publication"]["known"]["74"]==[] and hist["delayed-publication"]["known"]["75"][0]["knowledge_available_at_utc"]==known+66
assert all(hist[t]["review"]["http"]==409 for t in ("missing-capture","corrupt-capture"))
print("PASS: revision knowledge, actual paper and export routes, linked snapshots, recorded decision review, and four Chromium replay journeys.")
