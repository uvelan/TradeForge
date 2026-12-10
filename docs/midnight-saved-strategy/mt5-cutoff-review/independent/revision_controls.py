"""Independent revision-history and integrity probes in disposable SQLite."""
import copy, json, os, sys, tempfile
from datetime import datetime,UTC
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from probe import png

out=Path(sys.argv[1]);src=Path.cwd();sys.path.insert(0,str(src))
with tempfile.TemporaryDirectory(prefix="ind-mt5-history-") as tmp:
    os.environ.update(TRADEFORGE_STORAGE=tmp,TRADEFORGE_DATA_DIR=tmp+"/research")
    sys.modules["MetaTrader5"]=None
    from fastapi.testclient import TestClient
    from research_backend.app import db,main,indicator_routes as routes
    db.initialize();cli=TestClient(main.app)
    fixture=json.loads((src/"docs/midnight-saved-strategy/mt5-time-review/independent/tradeforge-independent-legacy-61.json").read_bytes())
    close=fixture["alert_recorded_at"]-9
    ref={"event_key":fixture["event_key"],"status":fixture["status"]}
    feed="mt5:MetaQuotes-Demo"; clock=[close+9]; altered=[False]
    class Now(datetime):
        @classmethod
        def now(cls,tz=None):return datetime.fromtimestamp(clock[0],tz)
    def read(symbol,frame,limit,*,provenance,**kw):
        provenance.update(feed_id=feed,price_basis="BID")
        vals=copy.deepcopy(fixture["capture"]["primary" if symbol=="EURUSD" else "comparison"]["bars"])
        if altered[0] and symbol=="EURUSD":vals[0]["low"]-=0.01
        return vals
    body=dict(primary_symbol="EURUSD",comparison_symbol="GBPUSD",timeframe="M1",period=2,alignment_bars=0,
              available_through=fixture["confirmed_at"],alert_after=close-1)
    with patch.object(routes,"datetime",Now),patch.object(routes,"mt5_live_feed_id",lambda:feed),patch.object(routes,"mt5_rates",read):
        first=cli.post("/api/indicators/smt/live",json=body);first.raise_for_status()
        clock[0]=close+90;altered[0]=True
        later=cli.post("/api/indicators/smt/live",json=body);later.raise_for_status()
    def query(key,at):
        v=cli.get("/api/indicators/signals",params={"event_key":key,"as_of":at});v.raise_for_status()
        return [{k:e.get(k) for k in ("status","knowledge_available_at_utc")} for e in v.json()["items"]]
    result={"corrected_key":ref["event_key"],"as_of_correction":{str(dt):query(ref["event_key"],close+dt) for dt in (1,9,89,90,91)}}
    corrected=ref|dict(status="SMT_SOURCE_CORRECTED")
    def post_snapshot(ref,cutoff):
        resp=cli.post("/api/chart-snapshots",json=dict(symbol="EURUSD",source="MT5",timeframe="M1",signal_reference=ref,cutoff=cutoff,png=png()))
        result={"post":resp.status_code,"detail":resp.json().get("detail")}
        if resp.is_success:
            stored=cli.get("/api/chart-snapshots/"+resp.json()["id"]);stored.raise_for_status()
            result["fields"]={k:stored.json().get(k) for k in ("cutoff","cutoff_domain","signal_transition_at_utc","signal_knowledge_available_at_utc")}
        return result
    result["correction_snapshots"]={str(dt):post_snapshot(corrected,close+dt) for dt in (89,90)}
    result["historical"]={}
    for mode in ("trusted-alert","missing-receipt","delayed-publication","missing-capture","corrupt-capture"):
        key=sha256(mode.encode()).hexdigest()
        event=copy.deepcopy(fixture);event["event_key"]=key;event.pop("alert_recorded_at")
        alert=copy.deepcopy(event);alert["alert_recorded_at"]=close+9
        if mode=="delayed-publication":event.update(observed_at_utc=close+9,watch_published_at=close+75)
        if mode=="missing-capture":event.pop("capture")
        if mode=="corrupt-capture":event["capture"]["comparison"]["bars"][2]["close"]+=.005
        raw=json.dumps(event,sort_keys=True)
        with db.transaction() as cx:
            cx.execute("insert into smt_event_history values(?,?,?,?,?)",(key,mode,event["status"],event["confirmed_at"],raw))
            if mode!="missing-receipt":
                cx.execute("insert into smt_alerts values(?,?,?,?)",(key,mode,event["confirmed_at"],json.dumps(alert,sort_keys=True)))
        basis=dict(event_key=key,status=fixture["status"])
        data={"known":{str(dt):query(key,close+dt) for dt in (8,9,74,75)}}
        if mode in ("corrupt-capture","missing-capture"):
            plan=dict(symbol="EURUSD",strategy="Fixture test",timeframe="M1",direction="BUY",entry="1.12",stop="1.119",target="1.122",equity_usd=10000,risk_percent=1,pip_value_per_lot_usd=10,signal_reference=basis,
                    **{k:"Controlled fixture" for k in ("context","observation","evidence","hypothesis","setup","trigger","invalidation")})
            tr=cli.post("/api/trades",json=plan);tr.raise_for_status();id=tr.json()["id"]
            cli.post("/api/trades/"+id+"/decline",json={"reason":"Fixture no trade"}).raise_for_status()
            rev=cli.get(f"/api/learning/reviews/{id}/1")
            data["review"]={"http":rev.status_code,"detail":rev.json().get("detail")}
        data["unchanged_bytes"]=db.one("select payload from smt_event_history where event_key=?",(key,))["payload"]==raw
        result["historical"][mode]=data
    import base64
    # Original-format bytes. The old producer could persist a native position as cutoff.
    img=base64.b64decode(png())
    meta=dict(symbol="EURUSD",timeframe="M1",source="MT5",signal_reference=ref,
        cutoff=fixture["confirmed_at"],signal_transition_at=fixture["confirmed_at"],
        chart_context="FROZEN",authority="USER_CHART_CAPTURE",width=2,height=2)
    data=json.dumps(meta,sort_keys=True,separators=(",",":"))
    sid=sha256(data.encode()+img).hexdigest()
    with db.transaction() as cx:
        cx.execute("insert into chart_snapshots values(?,?,?,?)",(sid,data,img,"2026-12-09T10:31:00+00:00"))
    resp=cli.get("/api/chart-snapshots/"+sid);resp.raise_for_status()
    result["legacy_snapshot"]={"id":sid,"clock":resp.json().get("cutoff_domain"),
        "image_matches":cli.get("/api/chart-snapshots/"+sid+"/image").content==img,
        "original_metadata_matches":db.one("select metadata from chart_snapshots where id=?",(sid,))["metadata"]==data}
    out.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
