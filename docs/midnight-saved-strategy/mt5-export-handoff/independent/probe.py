"""Independent public-API and Chromium probe. Run with the tested checkout as cwd."""
from pathlib import Path
import argparse, base64, hashlib, io, json, os, subprocess, sys, tempfile, zipfile
from datetime import datetime, UTC

HERE = Path(__file__).resolve().parent
SHA = lambda b: hashlib.sha256(b).hexdigest()
def run(temp, out, rev, browser):
    root=Path.cwd(); sys.path.insert(0,str(root))
    os.environ.update(TRADEFORGE_STORAGE=str(temp),TRADEFORGE_DATA_DIR=str(temp/"research"))
    sys.modules["MetaTrader5"]=None
    from research_backend.app import main, db, domain
    from fastapi.testclient import TestClient
    from scripts.verify_midnight_operator import server
    from scripts.verify_saved_midnight_browser import frontend_preview
    db.initialize()
    api=TestClient(main.app)
    path=root/"docs/midnight-saved-strategy/mt5-time-review/independent/tradeforge-independent-legacy-61.json"
    raw=path.read_bytes(); event=json.loads(raw); ref={k:event[k] for k in ("event_key","status")}
    known=event["alert_recorded_at"]; close=known-9
    assert (known,close)==(1796812209,1796812200)
    with db.transaction() as cx:
        cx.execute("insert into smt_event_history values(?,?,?,?,?)",(ref["event_key"],"review",ref["status"],event["confirmed_at"],json.dumps(event)))
    # Original stored alert_recorded_at is retained. Check the application's interpretation.
    evidence=api.get("/api/indicators/signals/"+ref["event_key"],params=dict(status=ref["status"])).raise_for_status().json()
    assert evidence["knowledge_available_at_utc"]==known
    iso=lambda t:datetime.fromtimestamp(t, UTC).isoformat()
    # Add a second revision under the SAME event key, without altering the original receipt.
    later=known+60
    amended=dict(event,status="SMT_SOURCE_CORRECTED",source_correction=dict(previous_status=ref["status"],observed_at=later,changes=[]),
        transitions=[*event["transitions"],dict(status="SMT_SOURCE_CORRECTED",time=later)])
    corrected={k:amended[k] for k in ("event_key","status")}
    with db.transaction() as cx:
        cx.execute("insert into smt_source_corrections values(?,?,?,?)",(ref["event_key"],"review",later,json.dumps(amended)))
    import struct,zlib
    def chunk(tag,data):
        return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
    png=b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(bytes(4)))+chunk(b"IEND",b"")
    plan=dict(symbol="EURUSD",timeframe="M1",strategy="Independent frozen chart verification",direction="BUY",entry="1.12",stop="1.119",target="1.122",
        equity_usd=10000,risk_percent=1,pip_value_per_lot_usd=10,**{k:"Independent fixture verification" for k in ("context","observation","evidence","hypothesis","setup","trigger","invalidation")})
    ev=dict(revision=rev,classification="Original recorded MT5 receipt in temporary SQLite. Native terminal disabled.",fixture_sha256=SHA(raw),
        reference=ref,market_close_utc=iso(close),knowledge_available_at_utc=iso(known),native_final_bar=event["capture"]["primary"]["bars"][-1]["time"],exports=[])
    def counts():
        return dict(rows=db.one("select count(*) n from ai_packages")["n"],zip=len(list(domain.EXPORT_DIR.glob("*.zip"))),pending=len(list(domain.EXPORT_DIR.glob("*.pending"))))
    for name,snap_cut,snap_ref,plan_cut,direct in [
        ("snapshot_only_before",known,ref,close+1,None),("direct_with_earlier_chart",close+1,None,known,ref),
        ("snapshot_only_equality",known,ref,known,None),("direct_equality",known,None,known,ref),
        ("retrospective_unknown",None,ref,known,None),
        ("direct_correction_earlier_chart",known,ref,later,corrected),
        ("two_revisions_equality",later,ref,later,corrected)]:
        snap=api.post("/api/chart-snapshots",json=dict(symbol="EURUSD",source="MT5",timeframe="M1",signal_reference=snap_ref,cutoff=snap_cut,png=base64.b64encode(png).decode()))
        snap.raise_for_status(); sid=snap.json()["id"]
        p=api.post("/api/trades",json=plan|dict(knowledge_cutoff_utc=iso(plan_cut),snapshot_id=sid,signal_reference=direct));p.raise_for_status()
        uid=p.json()["id"]; n=counts()
        resp=api.post("/api/ai/exports/"+uid); body=resp.json(); after=counts()
        row=dict(case=name,snapshot=snap.json(),plan_response=p.json(),plan_cutoff_utc=iso(plan_cut),plan_reference=direct,
            http=resp.status_code,response=body,write_delta={k:after[k]-n[k] for k in n})
        if resp.is_success:
            z=api.get(body["download_url"].removeprefix("/research"));z.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(z.content)) as zip:
                manifest=json.loads(zip.read("manifest.json")); meta=json.loads(zip.read("data/chart_metadata.json"))
                members={n:SHA(zip.read(n)) for n in zip.namelist()}
                assert members["data/chart.png"]==SHA(png)
                assert all(members[n]==h for n,h in manifest["evidence_snapshot"]["components_sha256"].items())
                row.update(zip_members=members,manifest=manifest,png_metadata=meta,signals={})
                for n in members:
                    if "signal" in n and n.endswith(".json"):
                        sig=json.loads(zip.read(n));row["signals"][n]={k:sig.get(k) for k in ("event_key","status","alert_recorded_at","observed_at_utc","knowledge_available_at_utc","confirmed_at","confirmed_at_utc","source_correction","transitions")}
        ev["exports"].append(row)
    out.write_text(json.dumps(ev,indent=2)+"\n",encoding="utf8")
    if browser:
        r=api.post("/api/replay/sessions",json=dict(symbol="EURUSD",source="MT5",timeframe="M1",signal_reference=ref));r.raise_for_status()
        session=r.json();sid=session["id"];api.post("/api/replay/sessions/"+sid+"/checkpoint",json=dict(position=8,bookmarks=[])).raise_for_status()
        (temp/"sitecustomize.py").write_text("import sys\nsys.modules['MetaTrader5']=None\n",encoding="utf8")
        os.environ["PYTHONPATH"]=os.pathsep.join((str(temp),str(root)))
        with server(root,temp,temp) as cli, frontend_preview(cli.base_url.port,temp) as url:
            result=temp/"browser.json"
            subprocess.run(["node",str(HERE/"terminal.cjs"),url,str(root/"frontend"),sid,str(result)],check=True)
            ev["browser"]=json.loads(result.read_bytes())
        out.write_text(json.dumps(ev,indent=2)+"\n",encoding="utf8")
    print([(r["case"],r["http"],r["write_delta"]) for r in ev["exports"]])
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("out",type=Path);p.add_argument("revision");p.add_argument("--browser",action="store_true");a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="review-handoff-") as d:run(Path(d),a.out,a.revision,a.browser)
