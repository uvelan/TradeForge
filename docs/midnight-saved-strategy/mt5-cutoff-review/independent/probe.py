"""Independent HTTP and Chromium review, run from the checkout being tested."""
import argparse, base64, hashlib, json, os, sqlite3, struct, subprocess, sys, tempfile, zlib
from datetime import datetime, UTC
from pathlib import Path
from unittest.mock import patch

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()

def png():
    def chunk(tag,data):
        return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
    return base64.b64encode(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",2,2,8,2,0,0,0))
                            +chunk(b"IDAT",zlib.compress(b"\0"*14))+chunk(b"IEND",b"")).decode()

def run(args,store):
    src=Path.cwd()
    os.environ.update(TRADEFORGE_STORAGE=str(store),TRADEFORGE_DATA_DIR=str(store/"research"))
    sys.path.insert(0,str(src))
    sys.modules["MetaTrader5"]=None
    from research_backend.app import db, main, indicator_routes, domain
    from fastapi.testclient import TestClient
    from scripts.verify_saved_midnight_browser import frontend_preview
    from scripts.verify_midnight_operator import server
    fixture=json.loads((src/"docs/midnight-saved-strategy/mt5-time-review/independent/tradeforge-independent-legacy-61.json").read_bytes())
    ref={k:fixture[k] for k in ("status","event_key")}
    t=fixture["alert_recorded_at"]-9
    db.initialize()
    main.app.state.smt_monitor={}
    client=TestClient(main.app)
    def capture(symbol,frame,limit,*,provenance,**kw):
        provenance.update(feed_id="mt5:MetaQuotes-Demo",price_basis="BID")
        return fixture["capture"]["primary" if symbol=="EURUSD" else "comparison"]["bars"]
    class Frozen(datetime):
        @classmethod
        def now(cls,tz=None):
            return datetime.fromtimestamp(t+9,tz)
    with patch.object(indicator_routes,"mt5_rates",capture),patch.object(indicator_routes,"mt5_live_feed_id",lambda:"mt5:MetaQuotes-Demo"),patch.object(indicator_routes,"datetime",Frozen):
        out=client.post("/api/indicators/smt/live",json=dict(primary_symbol="EURUSD",comparison_symbol="GBPUSD",timeframe="M1",
                   available_through=fixture["confirmed_at"],alert_after=t-5,period=2,alignment_bars=0)).json()
    [a]=out["alerts"]
    assert a["event_key"]==ref["event_key"] and a["alert_recorded_at"]==t+9 and a["confirmed_at_utc"]==t
    counts=lambda table:db.one("SELECT count(*) AS n FROM "+table)["n"]
    def search(**params):
        r=client.get("/api/indicators/signals",params=dict(event_key=ref["event_key"],**params));r.raise_for_status()
        return [x["status"] for x in r.json()["items"]]
    ev=dict(revision=args.rev,classification="controlled MT5 adapter, disposable SQLite",fixture_sha256={k:v["sha256"] for k,v in fixture["capture"].items()},
            alert={k:a.get(k) for k in ("event_key","confirmed_at","confirmed_at_utc","available_at","observed_at_utc","alert_recorded_at","confirmation_bar_time")},
            event_search=search(start=t,end=t+1),as_of={str(dt):search(as_of=t+dt) for dt in (1,8,9,10)},snapshots=[])
    snap=dict(symbol="EURUSD",source="MT5",timeframe="M1",png=png(),signal_reference=ref)
    for dt in (1,60):
        before=counts("chart_snapshots");r=client.post("/api/chart-snapshots",json=snap|dict(cutoff=t+dt));body=r.json()
        get=client.get("/api/chart-snapshots/"+body["id"]).json() if "id" in body else {}
        ev["snapshots"].append(dict(cutoff=t+dt,status=r.status_code,writes=counts("chart_snapshots")-before,
            saved=body,read=get))
    plan=dict(symbol="EURUSD",strategy="Independent SMT fixture",timeframe="M1",direction="BUY",
              entry="1.12",stop="1.119",target="1.122",equity_usd=10000,risk_percent=1,pip_value_per_lot_usd=10,
              signal_reference=ref,**{k:"Independent controlled fixture" for k in ("context","observation","evidence","hypothesis","setup","trigger","invalidation")})
    ev["decision_reviews"]=[]
    saved=None
    for dt in (1,9,60):
        p=plan|dict(knowledge_cutoff_utc=datetime.fromtimestamp(t+dt,UTC).isoformat())
        with patch.object(domain,"utc_now",lambda:p["knowledge_cutoff_utc"]):
            tr=client.post("/api/trades",json=p);tr.raise_for_status();trade=tr.json()["id"]
        exports=counts("ai_packages")
        with patch.object(domain,"utc_now",lambda:p["knowledge_cutoff_utc"]):
            package=client.post("/api/ai/exports/"+trade);exp=package.json()
        end=client.post("/api/trades/"+trade+"/decline",json={"reason":"Controlled fixture, no trade"});end.raise_for_status()
        url=f"/api/learning/reviews/{trade}/1"
        response=client.get(url);j=response.json()
        lanes=[]
        if response.status_code==200:
            for lane in j["prompt"]["lanes"]:
                keys=("time","open","high","low","close")
                bars=[{k:b[k] for k in keys} for b in lane["bars"]]
                lanes.append(dict(symbol=lane["symbol"],size=len(bars),sha256=digest(bars),
                                  metadata={k:v for k,v in lane.items() if k!="bars"}))
        summary=dict(cutoff=t+dt,status=response.status_code,detail=j.get("detail"),lanes=lanes,
                     visible_reference=j.get("prompt",{}).get("signal_reference"),prompt_hash=j.get("prompt_hash"),
                     package_http=package.status_code,package_detail=exp.get("detail"),package_writes=counts("ai_packages")-exports)
        if dt==9 and lanes:
            assess=client.post(url+"/assess",json=dict(prompt_hash=j["prompt_hash"],assessment="Checked original evidence without peeking."))
            summary["assess_status"]=assess.status_code;saved=(url,j["prompt_hash"])
        ev["decision_reviews"].append(summary)
    # Retained, generated BI5 bytes constitute an isolated price/tape fixture. No external prices or execution.
    import lzma
    from research_backend.app.historical_import import FEED,import_bi5
    from research_backend.app.storage import read_partition
    day=datetime.fromtimestamp(t,UTC)
    ticks=range(29*60*1000,31*60*1000,500)
    raw=lzma.compress(b"".join(struct.pack(">IIIff",ms,112003,112000,1,1) for ms in ticks))
    parts=import_bi5(raw,"EURUSD",day,10)["candle_datasets"]
    part=next(p for p in parts if p["timeframe"]=="M1" and p["price_basis"]=="BID")
    bar=next(b for b in read_partition(part) if b["time"]==t-60)
    ev["paper"]=[]
    for dt in (1,9):
        cutoff=t+dt
        snap=client.post("/api/chart-snapshots",json=dict(symbol="EURUSD",timeframe="M1",source="DUKASCOPY_SAVED",cutoff=cutoff,png=png(),
            lanes=[dict(role="primary",symbol="EURUSD",timeframe="M1",feed_id=FEED,price_basis="BID",bars=[bar],partitions=[{k:part[k] for k in ("id","sha256")}])]))
        snap.raise_for_status()
        tr=client.post("/api/trades",json=plan|dict(snapshot_id=snap.json()["id"],knowledge_cutoff_utc=datetime.fromtimestamp(cutoff,UTC).isoformat()))
        tr.raise_for_status()
        n=counts("plan_paper_events")
        result=client.post("/api/paper/plans/"+tr.json()["id"]+"/actions",json=dict(kind="ENTRY",quantity_eur=1000,version=1,sequence=1,decision_ms=cutoff*1000))
        pay=result.json()
        ev["paper"].append(dict(cutoff=cutoff,http=result.status_code,detail=pay.get("detail"),paper_status=pay.get("event",{}).get("status"),writes=counts("plan_paper_events")-n))
    ev["paper_ledger_size"]=counts("plan_paper_events")
    args.out.write_text(json.dumps(ev,indent=2),encoding="utf8")
    if args.browser:
        storage=store
        # The server helper points the child at this same disposable database.
        (store/"sitecustomize.py").write_text("import sys\nsys.modules['MetaTrader5'] = None\n",encoding="utf8")
        os.environ["PYTHONPATH"]=os.pathsep.join((str(store),str(src)))
        with server(src,store,storage) as api:
            if saved:
                r=api.get("/research"+saved[0]);r.raise_for_status();ev["assessment_after_restart"]={k:r.json()[k] for k in ("phase","prompt_hash")}
            with frontend_preview(api.base_url.port,storage) as origin:
                browser_json=store/"browser.json"
                subprocess.run(["node",str(Path(__file__).with_name("browser.cjs")),origin,str(src/"frontend"),str(browser_json)],check=True)
                ev["browser"]=json.loads(browser_json.read_bytes())
    args.out.write_text(json.dumps(ev,indent=2)+"\n",encoding="utf8")
    print(args.out)

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--out",type=Path,required=True);ap.add_argument("--rev",required=True);ap.add_argument("--browser",action="store_true")
    args=ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="ind-mt5-cutoff-") as d:run(args,Path(d))
