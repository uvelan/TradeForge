"""Independent saved archive Chromium journeys and an actual cross-version database upgrade."""
import argparse
from datetime import UTC,datetime
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
def digest(b):return sha256(b).hexdigest()
def execute(a):
    root=a.checkout.resolve()
    store=a.storage.resolve()
    sys.path.insert(0,str(root))
    sys.modules["MetaTrader5"]=None
    os.environ.update(TRADEFORGE_STORAGE=str(store),TRADEFORGE_DATA_DIR=str(store/"research"))
    def git(*cmd):return subprocess.check_output(["git","-C",str(root),*cmd],text=True).strip()
    assert not git("status","--porcelain")
    from research_backend.app import db,main
    from research_backend.app.storage import write_partition
    from fastapi.testclient import TestClient
    from scripts.verify_midnight_operator import server
    from scripts.verify_saved_midnight_browser import frontend_preview
    db.initialize(); api=TestClient(main.app)
    old=json.loads(a.seed.read_bytes())
    request={r["name"]:r for r in old["requests"]}
    assert old["revision"]=="28ac322c2c705690700a2b1f2228a5c16db9db1f"
    uid=request["forged_plan"]["response"]["id"];sid=request["forged"]["response"]["id"]
    pkg=request["forged_export"]["response"]
    plan=request["forged_plan"]["request"]
    source=root/"docs/midnight-saved-strategy/mt5-time-review/independent/tradeforge-independent-legacy-61.json"
    event=json.loads(source.read_bytes()); ref={k:event[k] for k in ("status","event_key")}
    def count(t):return db.one("select count(*) n from decision_review_steps where trade_id=?",(t,))["n"]
    def inspect(t,previous=None):
        base="/api/learning/reviews/"+t+"/1"
        def invoke(action,fn):
            n=count(t);r=fn();return dict(action=action,http=r.status_code,response=r.json(),new_steps=count(t)-n)
        get=invoke("open",lambda:api.get(base))
        h=get["response"].get("prompt_hash") or previous
        assert h
        def assess():return api.post(base+"/assess",json=dict(prompt_hash=h,assessment="Reviewed the frozen evidence and recorded my decision."))
        return [get,invoke("assess",assess),invoke("retry",assess)]
    def decline(t):return api.post("/api/trades/"+t+"/decline",json={"reason":"Independent offline practice"}).raise_for_status().json()
    def legacy_identity(t):
        row=db.one("select payload, created_at from decision_review_steps where trade_id=? and step='assessed'",(t,))
        view=api.get("/api/learning/reviews/"+t+"/1").raise_for_status().json()
        return dict(trade=t,storage_payload_sha256=digest(row["payload"].encode()),created_at=row["created_at"],prompt_hash=view["prompt_hash"],phase=view["phase"])
    def image_identity():
        image=api.get("/api/chart-snapshots/"+sid+"/image").raise_for_status().content
        raw=db.one("select metadata from chart_snapshots where id=?",(sid,))["metadata"]
        archive=api.get(pkg["download_url"].removeprefix("/research")).raise_for_status().content
        assert digest(archive)==pkg["sha256"] and digest(raw.encode()+image)==sid
        return dict(snapshot_id=sid,raw_metadata_sha256=digest(raw.encode()),png_sha256=digest(image),metadata=api.get("/api/chart-snapshots/"+sid).raise_for_status().json(),
                    old_package_sha256=digest(archive),old_package_id=pkg["package_id"])
    result=dict(revision=git("rev-parse","HEAD"),initial_git_status_porcelain="",source_fixture_sha256=digest(source.read_bytes()),old_origin=old["revision"],chart_identity=image_identity())
    if a.prepare:
        # Create a distinct historical assessment while leaving the original bad plan unassessed.
        legacy=api.post("/api/trades",json=plan).raise_for_status().json()["id"]
        decline(legacy); result["legacy_requests"]=inspect(legacy);result["legacy"]=legacy_identity(legacy)
        feed="mt5-"+digest(event["provenance"]["primary"]["feed_id"].encode())[:12]
        assert feed=="mt5-34f7bdfcb4b6"
        partition=write_partition("MT5",feed,"EURUSD","candles","M1",event["provenance"]["primary"]["price_basis"],event["capture"]["primary"]["bars"])
        catalog=db.one("SELECT id, sha256, feed_id, timeframe, price_basis, rows_count FROM datasets WHERE id=?",(partition["id"],))
        result["partition"]=catalog
        result["last_original_bar"]=event["capture"]["primary"]["bars"][-1]
        a.out.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
        return
    prep=json.loads(a.prepared.read_bytes())
    result["partition"]=prep["partition"]
    result["reopened_historical_assessment"]=legacy_identity(prep["legacy"]["trade"])
    assert result["reopened_historical_assessment"]==prep["legacy"]
    before=count(uid)
    export=api.post("/api/ai/exports/"+uid)
    result["reexport_before_decline"]=dict(http=export.status_code,response=export.json())
    decline(uid)
    cache=json.loads(a.before.read_bytes())["blind"][0]["response"]["prompt_hash"] if a.before else None
    result["blind"]=inspect(uid,cache)
    result["review_steps_delta"]=count(uid)-before
    result["valid_controls"]={}
    for label,fields in [("exact_snapshot",dict(snapshot_id=request["utc_receipt_at_observation"]["response"]["id"])),("signal_only",dict(signal_reference=ref,snapshot_id=None))]:
        trade=api.post("/api/trades",json=plan|fields|dict(knowledge_cutoff_utc=datetime.fromtimestamp(event["alert_recorded_at"],UTC).isoformat())).raise_for_status().json()["id"]
        decline(trade); result["valid_controls"][label]=inspect(trade)
    a.out.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
    (store/"sitecustomize.py").write_text("import sys\nsys.modules['MetaTrader5']=None\n",encoding="utf8")
    os.environ["PYTHONPATH"]=os.pathsep.join((str(store),str(root)))
    with server(root,store,store) as cli,frontend_preview(cli.base_url.port,store) as origin:
        out=store/"browser.json"
        subprocess.run(["node",str(HERE/"terminal.cjs"),origin,str(root/"frontend"),uid,str(out)],check=True)
        result["browser"]=json.loads(out.read_bytes())
        for journey in result["browser"]["journeys"]:
            if journey["export_http"]!=201:continue
            journey_pkg=journey["export_response"]
            body=api.get(journey_pkg["download_url"].removeprefix("/research")).raise_for_status().content
            assert digest(body)==journey_pkg["sha256"]
            with ZipFile(BytesIO(body)) as z:
                journey["zip_manifest"]=json.loads(z.read("manifest.json"))
                journey["zip_members"]={n:digest(z.read(n)) for n in z.namelist()}
                if "data/chart_metadata.json" in z.namelist():journey["zip_chart"]=json.loads(z.read("data/chart_metadata.json"))
        path="/research/api/learning/reviews/"+prep["legacy"]["trade"]+"/1"
        result["after_server_restart"]=cli.get(path).raise_for_status().json()["prompt_hash"]
    result["chart_identity_after"]=image_identity()
    assert result["chart_identity"]==result["chart_identity_after"]
    a.out.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("checkout",type=Path);p.add_argument("storage",type=Path);p.add_argument("seed",type=Path);p.add_argument("out",type=Path)
    p.add_argument("--prepare",action="store_true");p.add_argument("--prepared",type=Path);p.add_argument("--before",type=Path)
    execute(p.parse_args())
