"""Check the independent raw receipts, including the red baseline, without an API."""
import json
from datetime import datetime
from pathlib import Path

HERE=Path(__file__).resolve().parent
def epoch(s):return datetime.fromisoformat(s).timestamp()
def verify(old,new):
    assert old["revision"]=="8abcb3a82e729369e852887a12a49012d49afefa"
    assert old["revision"]!=new["revision"] and len(new["revision"])==40
    assert old["reference"]==new["reference"] and old["fixture_sha256"]==new["fixture_sha256"]
    close=1796812200
    sess="5b73abaf8fc8337930cceac2c0642c4449fa066ab5c48cd5de7bd9f7d42931d5"
    for result,baseline in [(old,True),(new,False)]:
        rows={r["case"]:r for r in result["exports"]}
        for case in ("snapshot_only_before","direct_with_earlier_chart","retrospective_unknown","direct_correction_earlier_chart"):
            r=rows[case]
            assert r["http"]==(201 if baseline else 422),r
            assert r["write_delta"]==dict(rows=int(baseline),zip=int(baseline),pending=0),r
        for case,signals,cutoff in [("snapshot_only_equality",["SMT_CONFIRMED"],close+9),
                                   ("direct_equality",["SMT_CONFIRMED"],close+9),
                                   ("two_revisions_equality",["SMT_SOURCE_CORRECTED","SMT_CONFIRMED"],close+69)]:
            r=rows[case]; assert r["http"]==201 and r["write_delta"]==dict(rows=1,zip=1,pending=0)
            m=r["manifest"]
            assert r["zip_members"]["data/chart.png"]=="c47dd9465c00e9a0c8b85e9ea58d3034a0d23b9cf926113602f3460752a4eb96"
            assert r["png_metadata"]["cutoff"]==cutoff
            expected=([] if case=="snapshot_only_equality" else signals[:1]) if baseline else signals
            assert sorted(x["status"] for x in r["signals"].values())==sorted(expected),r
            assert all(x["event_key"]==result["reference"]["event_key"] for x in r["signals"].values())
            if not baseline:
                assert epoch(m["knowledge_cutoff_utc"])==cutoff<epoch(m["generated_at"])
                assert all(n in m["evidence_snapshot"]["components_sha256"] for n in r["signals"])
        assert sorted(c["attached"] for c in result["browser"])==[False,True]
        for c in result["browser"]:
            expected=close+(7200 if baseline else 0)
            assert c["session_id"]==sess and c["checkpoint"]==dict(position=9,bookmarks=[9])
            assert c["last_candle"]["time"]==1796819340 and c["last_candle"]["session_utc_open"]==close-60
            assert "10:30:00" in c["replay_output"] and any("10:29:00" in v for v in c["bookmark_labels"])
            assert epoch(c["inspector_datetime"])==expected
            assert c["http"]==201 and c["persisted_version"]["version"]==1
            assert all(epoch(s)==expected for s in (c["draft_cutoff"],c["submission"]["knowledge_cutoff_utc"],c["persisted_version"]["plan"]["knowledge_cutoff_utc"]))
            assert (c["displayed_draft_cutoff"] is None if baseline else epoch(c["displayed_draft_cutoff"])==expected)
            assert not c["submission"].get("signal_reference")
            if c["attached"]:
                assert c["reopened_snapshot"]["id"]==c["submission"]["snapshot_id"]
                for p in [c["chart_submission"],c["reopened_snapshot"]]:
                    assert p["chart_cutoff_native"]==1796819400 and p["cutoff"]==close
            else:
                assert not c["submission"].get("snapshot_id")
if __name__=="__main__":
    verify(*(json.loads((HERE/n).read_bytes()) for n in ("before.json","after.json")))
    print("PASS - both export variants, independent revision and equality controls, two persisted Chromium handoffs")
