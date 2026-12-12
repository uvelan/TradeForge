"""Chromium controls for summer, an undocumented broker and an archive with a UTC clock."""
import argparse, json, os, subprocess, sys, tempfile
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

def run(kind,output):
    root=Path.cwd()
    sys.path.insert(0,str(root))
    with tempfile.TemporaryDirectory(prefix="ind-cutoff-replay-control-") as temp:
        store=Path(temp)
        (store/"sitecustomize.py").write_text("import sys\nsys.modules['MetaTrader5']=None\n",encoding="utf8")
        os.environ.update(TRADEFORGE_STORAGE=temp,TRADEFORGE_DATA_DIR=str(store/"research"),PYTHONPATH=os.pathsep.join((temp,str(root))))
        sys.modules["MetaTrader5"]=None
        from fastapi.testclient import TestClient
        from research_backend.app import db, main, indicator_routes as r
        from research_backend.app.storage import write_partition
        from scripts.verify_midnight_operator import server
        from scripts.verify_saved_midnight_browser import frontend_preview
        db.initialize(); cli=TestClient(main.app)
        ref=json.loads((root/"docs/midnight-saved-strategy/mt5-time-review/independent/tradeforge-independent-legacy-61.json").read_bytes())
        utc=int(datetime(2026,6,11,10,30,tzinfo=UTC).timestamp())
        native=utc+(10800 if kind=="summer" else 0)
        def bars(lane):
            return [b|dict(time=native-600+60*i) for i,b in enumerate(ref["capture"][lane]["bars"])]
        if kind=="archive":
            req=dict(timeframe="M1",period=2,alignment_bars=0)
            for side,sym in (("primary","EURUSD"),("comparison","GBPUSD")):
                bs=bars(side)
                part=write_partition("DUKASCOPY","independent",sym,"candles","M1","BID",bs)
                req[side]=bs
                req[side+"_feed"]=dict(source="DUKASCOPY_SAVED",symbol=sym,feed_id="independent",price_basis="BID",dataset_id=part["id"])
            result=cli.post("/api/indicators/smt",json=req)
        else:
            feed="mt5:Undocumented" if kind=="unknown" else "mt5:MetaQuotes-Demo"
            class Now(datetime):
                @classmethod
                def now(cls,tz=None):return datetime.fromtimestamp(utc+9,tz)
            def prices(symbol,frame,n,*,provenance,**kw):
                provenance.update(feed_id=feed,price_basis="BID")
                return bars("primary" if symbol=="EURUSD" else "comparison")
            with patch.object(r,"mt5_rates",prices),patch.object(r,"mt5_live_feed_id",lambda:feed),patch.object(r,"datetime",Now):
                result=cli.post("/api/indicators/smt/live",json=dict(primary_symbol="EURUSD",comparison_symbol="GBPUSD",
                    timeframe="M1",period=2,alignment_bars=0,available_through=native,alert_after=utc-60))
        result.raise_for_status()
        event=result.json()["events"][0]
        extras={}
        from probe import png
        reference=dict(event_key=event["event_key"],status=event["status"])
        if kind=="unknown":
            for delta in (8,9):
                snap=cli.post("/api/chart-snapshots",json=dict(symbol="EURUSD",timeframe="M1",source="MT5",
                    signal_reference=reference,cutoff=utc+delta,png=png()))
                record={"post":snap.status_code,"detail":snap.json().get("detail")}
                if snap.is_success:
                    meta=cli.get("/api/chart-snapshots/"+snap.json()["id"]).json()
                    record.update(transition_utc=meta.get("signal_transition_at_utc"),knowledge=meta.get("signal_knowledge_available_at_utc"))
                extras[str(delta)]=record
        if kind=="archive":
            plan=dict(symbol="EURUSD",timeframe="M1",direction="BUY",strategy="Independent archive control",
                entry="1.12",stop="1.119",target="1.122",equity_usd=10000,risk_percent=1,pip_value_per_lot_usd=10,signal_reference=reference,
                **{k:"Independent fixture" for k in ("context","observation","evidence","hypothesis","setup","trigger","invalidation")})
            trade=cli.post("/api/trades",json=plan);trade.raise_for_status();id=trade.json()["id"]
            cli.post("/api/trades/"+id+"/decline",json={"reason":"Fixture no trade"}).raise_for_status()
            rev=cli.get(f"/api/learning/reviews/{id}/1");rev.raise_for_status()
            extras["archive_lanes"]=[dict(symbol=l["symbol"],bars=len(l["bars"]),partitions=l["partitions"]) for l in rev.json()["prompt"]["lanes"]]
        with server(root,store,store) as api,frontend_preview(api.base_url.port,store) as origin:
            browser=store/"control.json"
            subprocess.run(["node",str(Path(__file__).with_name("browser.cjs")),origin,str(root/"frontend"),str(browser)],check=True)
            evidence=json.loads(browser.read_bytes())
            assert evidence["session_event"]["event_key"]==event["event_key"]
            output.write_text(json.dumps(dict(extras=extras,control=kind,expected_nominal=utc,native=native,**evidence),indent=2)+"\n",encoding="utf8")

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("kind",choices=("summer","unknown","archive"));ap.add_argument("out",type=Path)
    args=ap.parse_args();run(args.kind,args.out)
