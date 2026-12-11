"""Cross-check the independently collected API, Chromium, ZIP, and upgrade evidence."""
from datetime import datetime
import json
from pathlib import Path
HERE=Path(__file__).resolve().parent
def epoch(s):return int(datetime.fromisoformat(s).timestamp())
def check(prepared,before,after):
    assert prepared["revision"]==before["revision"]=="ffa403ce562f45ca4ae9bee6d8a9c908dd48f1b7"
    assert len(after["revision"])==40 and after["revision"]!=before["revision"]
    assert prepared["partition"]==before["partition"]==after["partition"]
    part=before["partition"];assert part["feed_id"]=="mt5-34f7bdfcb4b6" and part["rows_count"]==10
    assert before["source_fixture_sha256"]==after["source_fixture_sha256"]=="44a899784246212fd5e79ebc932034539cbe7656083d3353b609899592c2a362"
    close=1796812200;native=close+7200;known=close+9
    sess=before["browser"]["journeys"][0]["session_id"]
    for original,result in [(True,before),(False,after)]:
        assert result["initial_git_status_porcelain"]==""
        assert result["old_origin"]=="28ac322c2c705690700a2b1f2228a5c16db9db1f"
        assert result["reexport_before_decline"]["http"]==422
        assert result["reopened_historical_assessment"]==prepared["legacy"]
        assert result["after_server_restart"]==prepared["legacy"]["prompt_hash"]
        assert result["chart_identity"]==result["chart_identity_after"]==prepared["chart_identity"]
        assert result["chart_identity"]["metadata"]["cutoff"]==native
        assert result["review_steps_delta"]==int(original)
        for n,r in enumerate(result["blind"]):
            if original:
                assert r["http"]==200 and r["new_steps"]==int(n==1)
                p=r["response"]["prompt"]
                assert p["cutoff"]==native and p["signal_reference"]["status"]=="SMT_CONFIRMED"
                assert [(x["symbol"],len(x["bars"]),x["revision_available_at_utc"]) for x in p["lanes"]]==[("EURUSD",10,known),("GBPUSD",10,known)]
            else:
                assert r["http"]==409 and r["new_steps"]==0 and list(r["response"])==["detail"]
        ui=result["browser"]["review"]
        if not original:
            assert ui["http"]==409 and result["blind"][0]["response"]["detail"] in ui["visible"] and ui["assessment_buttons"]==0
        for c in result["valid_controls"].values():
            assert [r["http"] for r in c]==[200,200,200]
            assert [r["new_steps"] for r in c]==[0,1,0]
            p=c[0]["response"]["prompt"]
            assert p["cutoff"]==known and p["signal_reference"]["status"]=="SMT_CONFIRMED"
            assert [(x["symbol"],len(x["bars"])) for x in p["lanes"]]==[("EURUSD",10),("GBPUSD",10)]
        assert [j["attached"] for j in result["browser"]["journeys"]]==[False,True]
        for j in result["browser"]["journeys"]:
            expected=native if original else close
            assert j["session_id"]==sess and j["slider"]=="9"
            assert j["checkpoint"]["bookmarks"]==[9] and j["checkpoint"]["position"]==9
            assert j["last_candle"]["time"]==native-60
            assert any(v.startswith("2026-12-09T") and epoch(v)==expected-60 for v in j["bookmark_labels"])
            if not original:assert j["last_candle"]["session_utc_open"]==close-60
            assert epoch(j["replay_output"].split(" ")[-1])==expected
            assert all(epoch(v)==expected for v in (j["draft_cutoff"],j["displayed_draft_cutoff"],j["inspector_datetime"],
                       j["submission"]["knowledge_cutoff_utc"],j["persisted_version"]["plan"]["knowledge_cutoff_utc"]))
            assert j["http"]==201 and j["persisted_version"]["version"]==1
            if j["attached"]:
                assert j["reopened_snapshot"]["id"]==j["submission"]["snapshot_id"]
                assert j["chart_submission"]["cutoff"]==j["reopened_snapshot"]["cutoff"]==expected
                if original:
                    assert j["export_http"]==422
                    continue
                assert j["chart_submission"]["chart_cutoff_native"]==native and j["reopened_snapshot"]["cutoff_domain"]=="UTC"
                assert j["zip_chart"]["cutoff"]==close and j["zip_members"]["data/chart.png"]==j["chart_png_sha256"]
            else:
                assert not j["submission"].get("snapshot_id")
            assert j["export_http"]==201 and epoch(j["zip_manifest"]["knowledge_cutoff_utc"])==expected
if __name__=="__main__":
    check(*(json.loads((HERE/file).read_bytes()) for file in ["prepared.json","before.json","after.json"]))
    print("PASS: saved MT5 Chromium plan and ZIP, blind eligibility, historical identity, and receipt equality")
