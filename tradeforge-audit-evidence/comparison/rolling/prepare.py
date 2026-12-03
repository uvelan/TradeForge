"""Independently derive rolling CRT warmup, capacity and replacement behavior."""
from datetime import datetime
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
EVIDENCE=HERE.parents[1]
raw=json.loads((EVIDENCE/"analyst/nov13-eurusd-m5-source.json").read_text())
provenance=json.loads((EVIDENCE/"analyst/provenance.json").read_text())


def stamp(s):
    return int(datetime.fromisoformat(s).timestamp())


def at(hm):
    return stamp(f"2026-11-13T{hm}Z")


fields=("open","high","low","close")
base=at("00:00")
bars=[{"time":stamp(r["time"]),**{k:D(r[k]) for k in fields}} for r in raw if stamp(r["time"])<at("04:10")]
partition=next(p for p in provenance if p["symbol"]=="EURUSD" and p["first_time"]=="2026-11-13T00:00:00+00:00")
assert [r["time"] for r in bars]==list(range(base,at("04:10"),300))
# A safely high absolute penetration threshold isolates capacity from sweep lifecycle.
assert max(r["high"] for r in bars)-min(r["low"] for r in bars)<D("0.01")


def expected(rows, cutoff, cap, anchor):
    references=[]
    for begin in range(base,cutoff,3600):
        end=begin+3600
        if end>cutoff or (anchor is not None and begin!=anchor):
            continue
        members=[r for r in rows if begin<=r["time"]<end]
        if [r["time"] for r in members]!=list(range(begin,end,300)):
            continue
        high=max(r["high"] for r in members)
        low=min(r["low"] for r in members)
        assert high>low
        values=(members[0]["open"], high, low, members[-1]["close"])
        references.append({"start":begin,"release":end,"ohlc":list(map(float,values)),
                           "midpoint":float((high+low)/2),"constituents":len(members)})
    evictions=[]
    for gone, new in zip(references,references[cap:]):
        evictions.append({"start":gone["start"],"release":new["release"],"replacement_start":new["start"]})
    return {"formations":references,"evictions":evictions,
            "live":sorted(r["start"] for r in references[-cap:]),"sweeps":[]}


cases=[]
for case,cap,anchor,rows in (("rolling-2",2,None,bars), ("rolling-3",3,None,bars),
                             ("anchored-2",2,base,bars), ("clipped-rolling-2",2,None,bars[1:])):
    for tm in ("00:55","01:00","01:05","02:55","03:00","03:05","03:55","04:00","04:05"):
        stop=at(tm)
        options={"reference_frame":"H1","reference_mode":"aggregated","market_schedule":{"kind":"forex_weekly"},
                 "min_penetration":.01,"max_ranges":cap}
        if anchor is not None:
            options["reference_start"]=anchor
        body={"source":"DUKASCOPY_SAVED","symbol":"EURUSD","timeframe":"M5","price_basis":"BID",
              "feed_id":"dukascopy-web-m1-v1","partitions":[{k:partition[k] for k in ("id","sha256")}],
              "cutoff":stop,"frozen":True,"load_reference":False,
              "indicators":[{"id":"candle_range_theory","crt":options}],
              "candles":[{"time":r["time"],"available_at":r["time"]+300,**{k:float(r[k]) for k in fields}}
                         for r in rows if r["time"]+300<=stop]}
        cases.append({"case":case,"cutoff":tm,"body":body,"expected":expected(rows,stop,cap,anchor)})
out=HERE/"sealed-expectations.json"
out.write_text(json.dumps(cases,separators=(",",":"))+"\n",encoding="utf8")
(HERE/"seal.txt").write_text(sha256(out.read_bytes()).hexdigest()+"\n",encoding="utf8")
print(len(cases),"sealed cases")
