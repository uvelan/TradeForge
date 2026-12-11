"""Verify raw receipts recorded independently on both commits and across an upgrade."""
from datetime import datetime
import json
from pathlib import Path

HERE=Path(__file__).parent
def verify(before,after,upgrade):
    close=1796812200
    known=close+9
    native=close+7200
    assert before["revision"]=="28ac322c2c705690700a2b1f2228a5c16db9db1f"
    assert after["revision"]==upgrade["revision"]!=before["revision"]
    assert before["recorded_mt5"]==after["recorded_mt5"]
    assert before["controlled_bi5"]==after["controlled_bi5"]
    assert before["replay"]==after["replay"]
    assert not any(r["initial_git_status_porcelain"] for r in (before,after,upgrade))
    po="plan_paper_events"
    for baseline,result in [(True,before),(False,after)]:
        by={r["name"]:r for r in result["requests"]}
        honest,spoof=by["genuine_too_early"],by["forged"]
        assert honest["request"]|{"cutoff":native}==spoof["request"]
        assert honest["request"]["chart_cutoff_native"]==spoof["request"]["cutoff"]==native
        assert honest["request"]["cutoff"]==close and honest["http"]==409 and not any(honest["write_delta"].values())
        if baseline:
            assert spoof["http"]==201 and spoof["write_delta"]["chart_snapshots"]==1
            z=by["forged_export"]["downloaded_zip"]
            assert datetime.fromisoformat(z["manifest"]["knowledge_cutoff_utc"]).timestamp()==native
            assert z["chart_metadata"]["cutoff_domain"]=="UTC" and z["signal_fields"]["status"]=="SMT_CONFIRMED"
            assert z["signal_fields"]["alert_recorded_at"]==known
            assert z["members"]["data/chart.png"]==result["recorded_mt5"]["png_sha256"]
        else:
            assert spoof["http"] in (409,422) and not any(spoof["write_delta"].values())
            assert "forged_export" not in by
        for case,value,has_signal in [("unlinked",close,False),("exact",known,True)]:
            saved=by[case+"_export"]
            assert saved["http"]==201 and saved["write_delta"]["ai_packages"]==saved["write_delta"]["zip"]==1
            pack=saved["downloaded_zip"]
            assert datetime.fromisoformat(pack["manifest"]["knowledge_cutoff_utc"]).timestamp()==value
            assert ("data/signal.json" in pack["members"])==has_signal
            assert pack["members"]["data/chart.png"]==result["recorded_mt5"]["png_sha256"]
        assert result["unlinked_reopen"]["metadata"]["chart_cutoff_native"]==native
        assert result["unlinked_reopen"]["metadata"]["cutoff"]==close
        assert result["unlinked_reopen"]["png_sha256"]==result["recorded_mt5"]["png_sha256"]
        for case,at in [("early",close-1),("equality",known)]:
            stored=result["immutable_plan_versions"][case]
            assert stored["version"]==1 and stored["plan"]["signal_reference"] is None
            assert datetime.fromisoformat(stored["plan"]["knowledge_cutoff_utc"]).timestamp()==at
            assert by["imported_chart"]["response"]["signal_reference"] is None
            export,first,retry=[by[case+k] for k in ("_export","_entry","_retry")]
            assert first["request"]==retry["request"]
            if case=="early":
                assert export["http"]==422 and not any(export["write_delta"].values())
                if not baseline:
                    assert first["http"]==retry["http"]==409
                    assert not any(first["write_delta"].values()) and not any(retry["write_delta"].values())
                    continue
            else:
                assert export["http"]==201
            fill=first["response"]
            assert first["http"]==retry["http"]==200
            assert first["write_delta"][po]==1 and not any(retry["write_delta"].values())
            assert fill["fill_id"]==retry["response"]["fill_id"] and fill["plan_version_id"]==stored["id"]
            assert fill["event"]["status"]=="PAPER_FILLED"
            assert fill["event"]["order"]["quantity_units"]==fill["event"]["position_units"]==1000
            assert fill["quote"]["time_ms"]==(known+1)*1000 and fill["side"]=="ASK"
    corrected={r["name"]:r for r in after["requests"]}
    saved=corrected["imported_linked_chart"]["response"]
    assert len(saved["lanes"])==2 and saved["signal_reference"]["status"]=="SMT_CONFIRMED"
    for role in ("chart_ref","direct_ref"):
        early=corrected[role+"_early_entry"]
        assert early["http"]==409 and not any(early["write_delta"].values())
        assert corrected[role+"_early_export"]["http"]==422
        assert corrected[role+"_equality_export"]["http"]==201
        accepted=corrected[role+"_equality_entry"]
        assert accepted["http"]==200 and accepted["write_delta"][po]==1
        assert accepted["response"]["event"]["position_units"]==1000
        if role=="chart_ref":
            assert accepted["response"]["signal_reference"] is None and accepted["response"]["snapshot_id"]==saved["id"]
        else:
            assert accepted["response"]["signal_reference"]==after["recorded_mt5"]["signal"]
    old={r["name"]:r for r in before["requests"]}
    up={r["name"]:r for r in upgrade["requests"]}
    assert upgrade["before"]==upgrade["after"]
    assert upgrade["before"]["downloaded"]==old["forged_export"]["response"]["sha256"]
    assert upgrade["before"]["snapshot_id"]==old["forged"]["response"]["id"]
    assert up["legacy_reexport"]["http"] in (409,422) and not any(up["legacy_reexport"]["write_delta"].values())
    assert up["preexisting_entry_retry"]["http"]==200 and not any(up["preexisting_entry_retry"]["write_delta"].values())
    assert up["preexisting_entry_retry"]["response"]["fill_id"]==old["early_entry"]["response"]["fill_id"]
    assert up["preexisting_close"]["response"]["event"]["position_units"]==0
if __name__=="__main__":
    verify(*(json.loads((HERE/n).read_bytes()) for n in ("before.json","after.json","upgrade.json")))
    print("PASS: public snapshot admission, historical re-export, paper entry/retry, boundary equality and position management")
