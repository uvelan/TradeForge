"""Independent read-only MT5 clock review. Run with checkout as cwd, no terminal access."""
from __future__ import annotations
import json, os, sys, tempfile, subprocess, hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import ExitStack
import sqlite3
sys.path.insert(0,str(Path.cwd()))
with tempfile.TemporaryDirectory(prefix="tradeforge-clock-independent-") as tmp:
    os.environ.update(TRADEFORGE_STORAGE=tmp, TRADEFORGE_DATA_DIR=str(Path(tmp)/"research"))
    sys.modules["MetaTrader5"] = None
    from research_backend.app import indicator_history as history, indicator_routes as routes, market, db, main
    from fastapi.testclient import TestClient
    db.initialize()
    main.app.state.smt_monitor={}
    client=TestClient(main.app)
    feed="mt5:MetaQuotes-Demo"
    def send(url,data):
        reply=client.post("/api/indicators/"+url,json=data)
        assert reply.status_code==200,(url,reply.status_code,reply.text)
        return reply.json()
    def at(s):return datetime.fromisoformat(s).replace(tzinfo=UTC)
    def sec(s):return int(at(s).timestamp())
    def clock(when):
        class Frozen(datetime):
            @classmethod
            def now(cls,tz=None):return when if tz else when.replace(tzinfo=None)
        return Frozen
    def extract(x):return {k:v for k,v in x.items() if k not in ("capture","id","rules","primary","comparison","provenance","transitions","timing")}
    rows={"label":"controlled fixtures; no terminal, orders or persistent app data",
          "sha":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),"smt":[],"midnight":[],"quotes":[]}
    left=[16,18,22,18,16,18,25,18,16,18]
    right=[44,46,51,46,44,46,48,46,44,46]
    for date,ofs,server in [("2026-12-09",2,feed),("2026-06-11",3,feed),("2026-09-02",0,"mt5:undocumented")]:
        utc=sec(date+"T10:30:00");chart=utc+ofs*3600;now=utc+9
        pair = "EURUSD" if date.endswith("12-09") else "AUDUSD" if date.endswith("06-11") else "NZDUSD"
        def fetch(symbol,frame,limit,*,include_latest,provenance,last_open=None,**kw):
            provenance.update(feed_id=server,price_basis="BID")
            arr=left if symbol==pair else right
            return [dict(time=chart-600+i*60,open=x,high=x+.2,low=x-.2,close=x) for i,x in enumerate(arr)]
        query=dict(primary_symbol=pair,comparison_symbol="GBPUSD",timeframe="M1",period=2,alignment_bars=0,
                   available_through=chart,alert_after=utc-5)
        with patch.object(routes,"datetime",clock(datetime.fromtimestamp(now,UTC))),patch.object(routes,"mt5_live_feed_id",lambda: server),patch.object(routes,"mt5_rates",fetch):
            result=send("smt/live",query)
            event=result["events"][0];alerts=result["alerts"]
            second=send("smt/live",query)
            watch={k:v for k,v in query.items() if k not in ("alert_after","available_through")}
            send("smt/monitor",{**watch,"enabled":False})
            with patch.object(routes,"time_ns",lambda:(utc-5)*10**9):
                send("smt/monitor",watch)
            routes.poll_monitor(main.app.state.smt_monitor)
            mon=client.get("/api/indicators/smt/monitor").json()
            latest=mon.get("latest_alert")
            saved=[x for x in client.get("/api/indicators/smt/alerts").json() if x["event_key"]==event["event_key"]]
            filt=client.get("/api/indicators/signals",params=dict(event_key=event["event_key"],start=utc-5,end=utc+10,as_of=utc+9)).json()
            rows["smt"].append(dict(utc_filter_status=[a["status"] for a in filt["items"]],server=server,date=date,utc=utc,native=chart,observed=now,marker=chart-60,
                    key=event["event_key"],event=extract(event),first=[extract(a) for a in alerts],
                    duplicate_count=len(second["alerts"]),monitor=extract(latest) if latest else None,monitor_error=mon.get("error"),durable=[extract(a) for a in saved]))
        if date=="2026-12-09":
            saved=client.get("/api/indicators/smt/alerts").json()[0]
            # A real old-style durable payload uses native confirmed_at and immutable feed provenance.
            with db.transaction() as cx:
                raw=json.loads(cx.execute("SELECT payload FROM smt_alerts WHERE event_key=?",(saved["event_key"],)).fetchone()[0])
                seed=Path(__file__).with_name("tradeforge-independent-legacy-61.json")
                if sys.argv[1].endswith("before-61.json"): seed.write_text(json.dumps(raw),encoding="utf8")
                raw=json.loads(seed.read_text(encoding="utf8"))
                # Seed a separate disposable historical alert; do not change any persisted record.
                raw["event_key"]="fixture-historical-key"
                old=json.dumps(raw,sort_keys=True)
                cx.execute("INSERT INTO smt_alerts VALUES(?,?,?,?)",(raw["event_key"],"historical-fixture-scope",chart,old))
            legacy=next(x for x in client.get("/api/indicators/smt/alerts").json() if x["event_key"]==raw["event_key"])
            with db.transaction() as cx:
                preserved=old==cx.execute("SELECT payload FROM smt_alerts WHERE event_key=?",(raw["event_key"],)).fetchone()[0]
            rows["legacy"]=dict(read=extract(legacy),original_preserved=preserved)
    for d,ut,bt in [("2026-12-09","05:00","07:00"),("2026-03-19","04:00","06:00"),("2026-10-29","04:00","06:00")]:
        start=sec(d+"T"+bt);instant=sec(d+"T"+ut)
        def bar(t,p):return dict(time=t,open=p,high=p+0.0001,low=p-0.0001,close=p)
        for ctx,delay,basis,absent,delta in [("overlap",0,"BID",False,900),("deferred",1001,"BID",False,900),("wrong_basis",0,"LAST_TRADE",False,900),
                                              ("absent",0,"BID",True,900),("early",0,"BID",False,59),("opening_close",0,"BID",False,60)]:
            source=bar(start,1.41329)
            if delay:source["available_at"]=instant+delay
            view=bar(start+(600 if delta>60 else 0),1.41329 if delta<=60 else 1.45483)
            calls=[]
            def archive(symbol,frame,lo,hi,provenance):
                calls.append([lo,hi]);provenance.update(feed_id=feed,price_basis=basis)
                return [] if absent else [source]
            with patch.object(history,"mt5_reference_candles",archive),patch.object(history,"datetime",clock(datetime.fromtimestamp(instant+900,UTC))):
                q=dict(source="MT5",symbol="AUDUSD",timeframe="M1",feed_id=feed,price_basis="BID",load_reference=True,
                       indicators=[dict(id="midnight_open")],cutoff=instant+delta)
                values=[]
                for bars in [[source,view] if view["time"]!=start else [source],[view]]:
                    v=send("evaluate",{**q,"candles":bars})["results"][0]
                    values.append(dict(last=(v["series"]["NY midnight open"] or [None])[-1],warnings=v["warnings"]))
            rows["midnight"].append(dict(date=d,case=ctx,cutoff=instant+delta,source=start,expected_close=instant+660,
                                         full=values[0],cropped=values[1],reads=calls))
    for label,receipt,server in [("2026-10-25T03:30:00.421","2026-10-25T01:30:00.421","MetaQuotes-Demo"),("2026-03-29T03:30:00.093","2026-03-29T01:30:00.093","MetaQuotes-Demo"),
      ("2026-12-09T12:30:00.591","2026-12-09T10:30:00.591","MetaQuotes-Demo"),("2026-06-11T13:30:00.142","2026-06-11T10:30:00.142","MetaQuotes-Demo"),
      ("2026-09-02T10:30:00.019","2026-09-02T10:30:00.019","Other")]:
        t=SimpleNamespace(time_msc=round(at(label).timestamp()*1000),bid=1.40102,ask=1.40110)
        for shift in ((0,30,30.001,-5,-5.001) if label.startswith("2026-12") else (0,)):
            try:out=market.tick_quote("EURUSD",t,server,at(receipt)+timedelta(seconds=shift))
            except (RuntimeError,ValueError) as e:out=dict(unavailable=str(e))
            rows["quotes"].append(dict(label=label,server=server,receipt=receipt,shift=shift,out=out))
            from research_backend.app import midnight_live
            terminal=SimpleNamespace(initialize=lambda **kw: True, symbol_select=lambda *_:True,
                    account_info=lambda:SimpleNamespace(server=server),terminal_info=lambda:SimpleNamespace(connected=True),
                    symbol_info_tick=lambda _:t)
            with patch.dict(sys.modules,{"MetaTrader5":terminal}),patch.object(market,"datetime",clock(at(receipt)+timedelta(seconds=shift))),patch.object(midnight_live,"datetime",clock(at(receipt)+timedelta(seconds=shift))):
                route=client.get("/api/market/quote",params={"symbol":"EURUSD","source":"MT5"})
                rows["quotes"][-1].update(route=dict(status=route.status_code,body=route.json()))
                if label[:10] in ("2026-10-25","2026-03-29"):
                    try:midnight_live.snapshot("EURUSD");reason="PROCEEDED"
                    except (RuntimeError,ValueError) as exc:reason=str(exc)
                    rows["quotes"][-1]["monitor"]=reason
    from research_backend.app.storage import write_partition
    pack=dict(timeframe="M1",period=2,alignment_bars=0,replay=True)
    for lane,pair,data in [("primary","EURUSD",left),("comparison","GBPUSD",right)]:
        bars=[dict(time=1718096400+i*60,open=x,high=x+0.2,low=x-0.2,close=x) for i,x in enumerate(data)]
        dataset=write_partition("DUKASCOPY","independent",pair,"candles","M1","BID",bars)
        pack[lane]=bars
        pack[lane+"_feed"]=dict(source="DUKASCOPY_SAVED",symbol=pair,feed_id="independent",price_basis="BID",dataset_id=dataset["id"])
    ans=send("smt",pack)
    rows["archive"]={"replay_payload_sha256":hashlib.sha256(json.dumps(ans,sort_keys=True,separators=(",",":")).encode()).hexdigest(),
                     "authority":ans["authority"],"confirmed_at":ans["events"][0]["confirmed_at"]}
    out=Path(sys.argv[1]);out.write_text(json.dumps(rows,indent=2,sort_keys=True)+"\n",encoding="utf8")
    print("Receipt",out,"SMT",[(x["date"],x["event"].get("available_at"),x["utc"]) for x in rows["smt"]])
    print("Midnight",[(x["case"],x["cropped"]["last"],x["cropped"]["warnings"]) for x in rows["midnight"][:6]])
    print("Quotes",[(x["label"],x["out"]) for x in rows["quotes"][:2]])
