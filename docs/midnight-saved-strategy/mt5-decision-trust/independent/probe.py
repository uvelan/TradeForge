"""Run outside the tested clean checkout, passing its checkout path and disposable storage."""
import argparse
import base64
from datetime import UTC, datetime
import hashlib
import io
import json
import lzma
import os
from pathlib import Path
import struct
import subprocess
import sys
import zipfile
import zlib

CLOSE=1796812200
KNOWN=CLOSE+9
NATIVE=CLOSE+7200
def sha(value):
    return hashlib.sha256(value).hexdigest()

def iso(t):
    return datetime.fromtimestamp(t, UTC).isoformat()

def image():
    def chunk(tag,data):
        return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(bytes(4)))+chunk(b"IEND",b"")

def run(args):
    root=args.checkout.resolve()
    def git(*cmd):
        return subprocess.check_output(["git","-C",str(root),*cmd],text=True).strip()
    revision=git("rev-parse","HEAD")
    clean=git("status","--porcelain")
    assert not clean,clean
    store=args.storage.resolve()
    if not args.upgrade:
        store.mkdir(parents=True,exist_ok=False)
    else:
        assert (store/"research/tradeforge.sqlite3").is_file()
    os.environ.update(TRADEFORGE_STORAGE=str(store),TRADEFORGE_DATA_DIR=str(store/"research"))
    sys.path.insert(0,str(root))
    sys.modules["MetaTrader5"]=None
    from fastapi.testclient import TestClient
    from research_backend.app import main,db,domain
    from research_backend.app.historical_import import FEED,import_bi5
    from research_backend.app.storage import read_partition
    db.initialize()
    api=TestClient(main.app)
    trace={"revision":revision,"initial_git_status_porcelain":clean,"source":"Independent local FastAPI TestClient, clean detached Git checkout and disposable SQLite","requests":[]}
    def counts():
        return {t:db.one("select count(*) n from "+t)["n"] for t in ("chart_snapshots","plan_versions","ai_packages","plan_paper_events")}|{
            "zip":len(list(domain.EXPORT_DIR.glob("*.zip"))),"pending":len(list(domain.EXPORT_DIR.glob("*.pending")))}
    def request(name,path,body=None):
        earlier=counts()
        r=api.post(path,json=body) if body is not None else api.post(path)
        delta={k:v-earlier[k] for k,v in counts().items()}
        result=r.json()
        trace["requests"].append(dict(name=name,path=path,request=body,http=r.status_code,response=result,write_delta=delta))
        return result
    def zip_members(pkg):
        z=api.get(pkg["download_url"].removeprefix("/research"));z.raise_for_status()
        assert sha(z.content)==pkg["sha256"]
        with zipfile.ZipFile(io.BytesIO(z.content)) as archive:
            manifest=json.loads(archive.read("manifest.json"))
            members={n:sha(archive.read(n)) for n in archive.namelist()}
            assert all(members[n]==h for n,h in manifest["evidence_snapshot"]["components_sha256"].items())
            snapshot=json.loads(archive.read("data/chart_metadata.json"))
            signal=json.loads(archive.read("data/signal.json")) if "data/signal.json" in members else None
        return dict(sha256=sha(z.content),manifest=manifest,members=members,chart_metadata=snapshot,
            signal_fields=signal and {k:signal[k] for k in ("event_key","status","confirmed_at","alert_recorded_at") if k in signal})
    def snapshot_bytes(sid):
        r=api.get("/api/chart-snapshots/"+sid+"/image");r.raise_for_status()
        return sha(r.content)
    plan=dict(symbol="EURUSD",timeframe="M1",strategy="Independent frozen chart verification",direction="BUY",entry="1.12000",stop="1.11900",target="1.12200",
        equity_usd=10000,risk_percent=1,pip_value_per_lot_usd=10,**{k:"Independent controlled practice" for k in ("context","observation","evidence","hypothesis","setup","trigger","invalidation")})
    def make_plan(name,sid,**other):
        return request(name,"/api/trades",plan|dict(snapshot_id=sid,**other))["id"]
    def export(name,uid):
        pkg=request(name,"/api/ai/exports/"+uid)
        if "package_id" in pkg:
            trace["requests"][-1]["downloaded_zip"]=zip_members(pkg)
        return pkg
    entry=dict(kind="ENTRY",version=1,sequence=1,quantity_eur=1000,decision_ms=KNOWN*1000)
    snap_path="/api/chart-snapshots"
    if args.upgrade:
        before=json.loads(args.upgrade.read_bytes())
        records={r["name"]:r for r in before["requests"]}
        sid=records["forged"]["response"]["id"]
        pkg=records["forged_export"]["response"]
        tid=records["forged_plan"]["response"]["id"]
        raw_meta=db.one("SELECT metadata FROM chart_snapshots WHERE id=?",(sid,))["metadata"]
        png=api.get(snap_path+"/"+sid+"/image").content
        assert sha(raw_meta.encode()+png)==sid
        identity=lambda:dict(snapshot_id=sid,png_sha=snapshot_bytes(sid),downloaded=zip_members(pkg)["sha256"],package_id=pkg["package_id"],trade_id=tid,
            raw_metadata_sha256=sha(db.one("SELECT metadata FROM chart_snapshots WHERE id=?",(sid,))["metadata"].encode()))
        trace["before"]=identity()
        export("legacy_reexport",tid)
        trace["after"]=identity()
        assert trace["before"]==trace["after"] and trace["after"]["downloaded"]==pkg["sha256"]
        # Original pre-fix position still supports an identical request and normal management.
        paper_uid=records["early_plan"]["response"]["id"]
        url="/api/paper/plans/"+paper_uid+"/actions"
        old_fill=records["early_entry"]["response"]["fill_id"]
        trace["original_fill_id"]=old_fill
        again=request("preexisting_entry_retry",url,entry)
        assert again["fill_id"]==old_fill
        close=request("preexisting_close",url,entry|dict(kind="CLOSE",sequence=2,decision_ms=(KNOWN+1)*1000))
        assert close["event"]["status"]=="PAPER_FILLED"
    else:
        raw=(root/"docs/midnight-saved-strategy/mt5-time-review/independent/tradeforge-independent-legacy-61.json").read_bytes()
        event=json.loads(raw)
        ref={k:event[k] for k in ("event_key","status")}
        assert event["confirmed_at"]==NATIVE and event["alert_recorded_at"]==KNOWN
        with db.transaction() as cx:
            cx.execute("insert into smt_event_history values(?,?,?,?,?)",(ref["event_key"],"independent",ref["status"],NATIVE,json.dumps(event)))
        trace["recorded_mt5"]=dict(fixture_sha256=sha(raw),signal=ref,feed=event["provenance"]["primary"]["feed_id"],utc_close=CLOSE,native_close=NATIVE,knowledge_utc=KNOWN,png_sha256=sha(image()))
        chart=dict(symbol="EURUSD",timeframe="M1",source="MT5",png=base64.b64encode(image()).decode(),signal_reference=ref,cutoff=CLOSE,chart_cutoff_native=NATIVE)
        request("genuine_too_early",snap_path,chart)
        forged=request("forged",snap_path,chart|dict(cutoff=NATIVE))
        if "id" in forged:
            export("forged_export",make_plan("forged_plan",forged["id"]))
        equality=dict(chart,cutoff=KNOWN);del equality["chart_cutoff_native"]
        exact=request("utc_receipt_at_observation",snap_path,equality)
        if "id" in exact:
            export("exact_export",make_plan("exact_plan",exact["id"]))
        session=api.post("/api/replay/sessions",json=dict(symbol="EURUSD",source="MT5",timeframe="M1",signal_reference=ref)).raise_for_status().json()
        trace["replay"]=dict(id=session["id"],last_bar=session["market"]["candles"][-1])
        genuine=chart|dict(signal_reference=None)
        if args.replay_proof:
            genuine["clock_replay_session_id"]=session["id"]
        clean_capture=request("unlinked_genuine",snap_path,genuine)
        if "id" in clean_capture:
            trace["unlinked_reopen"]=dict(metadata=api.get(snap_path+"/"+clean_capture["id"]).json(),png_sha256=snapshot_bytes(clean_capture["id"]))
            export("unlinked_export",make_plan("unlinked_plan",clean_capture["id"]))
        # Exact tick payload from the controlled December fixture.
        starts=[1740001,1799999,1800000,1801500,1808000,1809000,1810000,1811000]
        tape=lzma.compress(b"".join(struct.pack(">IIIff",ms,112004,112001,1,1) for ms in starts))
        day=datetime.fromtimestamp(CLOSE,UTC).replace(hour=0,minute=0)
        part=next(p for p in import_bi5(tape,"EURUSD",day,10)["candle_datasets"] if p["price_basis"]=="BID" and p["timeframe"]=="M1")
        bar=read_partition(part)[0]
        pin={k:part[k] for k in ("id","sha256")}
        lane=dict(role="primary",symbol="EURUSD",timeframe="M1",feed_id=FEED,price_basis="BID",partitions=[pin],bars=[bar])
        trace["controlled_bi5"]=dict(compressed_sha256=sha(tape),hour_ms=starts,source_pin=pin,bar=bar)
        frozen=request("imported_chart",snap_path,dict(symbol="EURUSD",timeframe="M1",source="DUKASCOPY_SAVED",cutoff=KNOWN,png=chart["png"],lanes=[lane]))
        for name,t in [("early",CLOSE-1),("equality",KNOWN)]:
            uid=make_plan(name+"_plan",frozen["id"],knowledge_cutoff_utc=iso(t))
            export(name+"_export",uid)
            path="/api/paper/plans/"+uid+"/actions"
            request(name+"_entry",path,entry)
            request(name+"_retry",path,entry)
            detail=api.get("/api/trades/"+uid).raise_for_status().json()["versions"][0]
            trace.setdefault("immutable_plan_versions",{})[name]={k:detail[k] for k in ("id","version","plan")}
        if args.replay_proof:
            # A controlled archive transition references BOTH production-imported BID lanes.
            peer_raw=lzma.compress(b"".join(struct.pack(">IIIff",ms,130004,130001,1,1) for ms in starts))
            peer=next(p for p in import_bi5(peer_raw,"GBPUSD",day,10)["candle_datasets"] if p["price_basis"]=="BID" and p["timeframe"]=="M1")
            peer_lane=lane|dict(role="comparison",symbol="GBPUSD",partitions=[{k:peer[k] for k in ("id","sha256")}],bars=[read_partition(peer)[0]])
            archived_ref=dict(event_key=sha(b"independent-controlled-bi5-comparison"),status="SMT_CONFIRMED")
            provenance={x["role"]:{k:x[k] for k in ("symbol","partitions","feed_id","price_basis")}|dict(source="DUKASCOPY_SAVED") for x in (lane,peer_lane)}
            archived=archived_ref|dict(provenance=provenance|dict(timeframe="M1"),transitions=[dict(status="SMT_CONFIRMED",time=KNOWN)])
            with db.transaction() as cx:
                cx.execute("insert into smt_event_history values(?,?,?,?,?)",(archived_ref["event_key"],"independent-archive",archived_ref["status"],KNOWN,json.dumps(archived)))
            linked=request("imported_linked_chart",snap_path,dict(symbol="EURUSD",timeframe="M1",source="DUKASCOPY_SAVED",cutoff=KNOWN,png=chart["png"],lanes=[lane,peer_lane],signal_reference=archived_ref))
            for role,direct,chart_id in [("chart_ref",None,linked["id"]),("direct_ref",ref,frozen["id"])]:
                for suffix,bound in [("early",KNOWN-1),("equality",KNOWN)]:
                    label=role+"_"+suffix
                    uid=make_plan(label+"_plan",chart_id,knowledge_cutoff_utc=iso(bound),signal_reference=direct)
                    export(label+"_export",uid)
                    request(label+"_entry","/api/paper/plans/"+uid+"/actions",entry)
    args.out.write_text(json.dumps(trace,indent=2)+"\n",encoding="utf8")
    print([(r["name"],r["http"],r["write_delta"]["plan_paper_events"]) for r in trace["requests"]])
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for field in ("checkout","storage","out"):parser.add_argument(field,type=Path)
    parser.add_argument("--upgrade",type=Path)
    parser.add_argument("--replay-proof",action="store_true",help="send the public replay session pin with the unlinked native coordinate")
    run(parser.parse_args())
