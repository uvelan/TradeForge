"""Record product HTTP responses at neutral cutoffs without consulting expectations."""
import gzip
import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

import httpx
import pyarrow.parquet as pq

root = Path(__file__).resolve().parents[2]
out = root/"tradeforge-audit-evidence/chart"
imports = json.loads((out/"imports.json").read_text())
calendar = {"kind":"forex_weekly"}

def dataset(symbol, days):
    chosen = [(r,p) for r in imports for p in r["candle_datasets"] if
              r["source"]["day"] in days and p["timeframe"]=="M5" and p["symbol"]==symbol]
    bars, pins = [], []
    for r,p in sorted(chosen,key=lambda z:z[0]["source"]["day"]):
        file = root/"storage/research/market"/p["relative_path"]
        assert sha256(file.read_bytes()).hexdigest()==p["sha256"]
        bars.extend([{key:row[key] for key in ("time","open","high","low","close")} for row in pq.read_table(file).to_pylist()])
        pins.append({key:p[key] for key in ("id","sha256")})
    return bars,dict(source="DUKASCOPY_SAVED",symbol=symbol,timeframe="M5",price_basis="BID",
                     feed_id="dukascopy-web-m1-v1",partitions=pins)

def stamp(hm,day="2026-11-13"):
    return int(datetime.fromisoformat(day+"T"+hm+":00+00:00").timestamp())

bars,feed=dataset("EURUSD",["2026-11-13"])
client=httpx.Client(base_url="http://127.0.0.1:8367/research/api",timeout=90,trust_env=False)
catalog=client.get("/indicators").raise_for_status().json()
(out/"catalog.json").write_text(json.dumps(catalog,indent=2))
counts={}
with gzip.open(out/"engine-observations.jsonl.gz","wt",encoding="utf8") as log:
    def post(case,path,body):
        response=client.post(path,json=body)
        row=dict(case=case,cutoff=body["cutoff"],spec=body.get("indicators"),
                 status=response.status_code,response=response.json())
        log.write(json.dumps(row,separators=(",",":"))+"\n")
        counts[str(response.status_code)]=counts.get(str(response.status_code),0)+1
    def run(case,spec,cutoffs,rows=bars,market=feed):
        for cutoff in cutoffs:
            body=dict(**market,load_reference=True,frozen=True,cutoff=cutoff,indicators=[spec],
                      candles=[dict(b,available_at=b["time"]+300) for b in rows if b["time"]+300<=cutoff])
            post(case,"/indicators/evaluate",body)
    for d in catalog:
        if d["period"] is None:
            continue
        for period in {d["period"],5}:
            # Include warm-up checkpoints and every requested intraday cutoff.
            checks={stamp(t) for t in ("08:00","08:05","08:10","12:00","12:05","12:10","15:00","15:05","15:10")}
            checks.update(bars[k]["time"]+300 for k in range(min(42,len(bars))))
            run("IND-"+d["id"].upper()+"-P"+str(period),dict(id=d["id"],period=period),sorted(checks))
    def event(case,spec,times):
        run(case,spec,[stamp(t) for t in times.split()])
    for choice in ("wick","close"):
        event("IND-FVG-"+choice,dict(id="fair_value_gap",fvg={"mitigation":choice}),"08:00 08:05 08:10 08:15 08:20 08:25 12:10 12:15 12:20")
        for v in (1,2):
            for candidates in (True,False):
                event("IND-STRUCT-"+choice+str(v)+str(candidates),dict(id="market_structure",structure=dict(price_source=choice,algorithm_version=v,wick_candidates=candidates)),
                      "08:45 08:50 08:55 09:35 09:40 09:45 09:50 13:00 13:05 13:10 13:15 13:20 13:25 13:30 13:35 13:40")
        for shape in ("wick","body"):
            event("IND-OB-"+choice+"-"+shape, dict(id="order_blocks",structure={"algorithm_version":2},ob=dict(mitigation=choice,geometry=shape)),"10:45 10:50 10:55 11:20 11:25 11:30 11:35")
    for eq in (1,5):
        event("IND-LIQ-"+str(eq),dict(id="liquidity_sweeps",liquidity={"equality_bps":eq}),"08:15 08:20 08:25 08:45 08:50 08:55 12:50 12:55 13:00 13:05 13:10 13:15")
    for ref,times in [("08:00","08:55 09:00 09:05 09:30 09:35 09:40"),("12:00","12:55 13:00 13:05 13:10")]:
        event("IND-CRT-"+ref,dict(id="candle_range_theory",crt=dict(reference_start=stamp(ref),reference_frame="H1",market_schedule=calendar)),times)
    for name,times in [("session_asia","08:55 09:00 09:05"),("session_london","16:55 17:00 17:05"),("session_new_york","21:55 22:00")]:
        event("IND-"+name.upper(),dict(id=name),times)
    for dates in (["2026-11-11","2026-11-12","2026-11-13"],["2026-11-17","2026-11-18"]):
        dr,df=dataset("EURUSD",dates)
        for schedule in ("continuous","forex_weekly","unknown"):
            for name in ("previous_day","previous_week"):
                run("IND-"+name+"-"+schedule,dict(id=name,schedule={"kind":schedule}),
                    [stamp("23:55",dates[-2])]+[stamp(tm,dates[-1]) for tm in ("00:00","00:05","00:10")],dr,df)
    _,other=dataset("GBPUSD",["2026-11-13"])
    for f in (feed,other):
        f.update(start=stamp("00:00"),end=stamp("22:00"),calendar=calendar)
    for confirm in (0,1):
        for mode in ("STRICT_RECORDED","HISTORICAL_SIMULATION"):
            for t in "09:00 09:05 09:10 09:15 09:25 09:30 09:35 09:40 12:50 12:55 13:00 13:20 13:25 13:30".split():
                post("IND-SMT-"+mode+str(confirm),"/indicators/smt/strict",dict(primary=feed,comparison=other,alignment_bars=0,
                     period=3,tolerance_bps=.5,confirmation_bars=confirm,availability_mode=mode,cutoff=stamp(t)))
print(datetime.now(timezone.utc).isoformat(), counts)
