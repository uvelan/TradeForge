"""Prepare expectations before requesting read-only results."""
from datetime import UTC, datetime
from decimal import Decimal as D
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parents[1]
sys.path.insert(0,str(EVIDENCE/"analyst"))
from oracle import read_market, stamp

market,_=read_market()
RAW={s:[r for r in m if stamp("2026-11-13T00:00Z")<=r["time"]<stamp("2026-11-13T22:00Z")] for s,m in market.items()}
S=json.loads((EVIDENCE/"analyst/structure-expectations.json").read_text())
SMT=json.loads((EVIDENCE/"analyst/event-expectations.json").read_text())
cases=[]
fx={"kind":"forex_weekly"}


def t(hm):
    return stamp(f"2026-11-13T{hm}Z")


def fields(r):
    return [float(r[k]) for k in ("open","high","low","close")]


def wire(rows,cutoff,step):
    return [dict(time=r["time"],open=float(r["open"]),high=float(r["high"]),low=float(r["low"]),close=float(r["close"]),
                 available_at=r["time"]+step) for r in rows if r["time"]+step<=cutoff]


def calc(case, spec, cutoff, expected, rows=None, tf="M5", step=300):
    candles=wire(RAW["EURUSD"] if rows is None else rows,cutoff,step)
    request=dict(source="DUKASCOPY_SAVED",symbol="EURUSD",price_basis="BID",feed_id="dukascopy-web-m1-v1",
                 timeframe=tf,cutoff=cutoff,frozen=True,indicators=[spec],candles=candles)
    cases.append(dict(case=case,path="/indicators/evaluate",body=request,expected=expected))


def prepare():
    rows=RAW["EURUSD"]
    for cutoff in map(t,("00:55","01:00","01:05","14:10","14:15","14:20")):
        for rule in ("earliest","strict"):
            variant=f"WICK-{rule.upper()}-5BPS"
            expect=sorted([x["side"].upper(),stamp(x["pivot"]["time"]),stamp(x["available"]),float(x["price"]),x["label"]]
                          for x in S[variant]["pivots"] if stamp(x["available"])<=cutoff)
            calc("STRUCT-"+rule,dict(id="market_structure",structure={"ties":rule}),cutoff,expect)

    true_ranges=[rows[0]["high"]-rows[0]["low"]]
    for a,b in zip(rows,rows[1:]):
        true_ranges.append(max(b["high"]-b["low"], abs(b["high"]-a["close"]), abs(b["low"]-a["close"])))
    atr=[None]*13+[sum(true_ranges[:14])/14]
    for tr in true_ranges[14:]:
        atr.append((13*atr[-1]+tr)/14)

    configs={"baseline":{}, "price":{"min_price":0.00013}, "bps":{"min_bps":1.1},
             "ticks":{"min_ticks":13,"tick_size":0.00001,"tick_size_reference":"source precision"},
             "ticks-missing":{"min_ticks":13},"atr":{"atr_multiple":0.45}, "body":{"displacement":"directional_body_bps_v1","min_body_bps":1.0}}
    for key,cfg in configs.items():
        cutoff=t("12:20")
        expected=[]
        # Scope to 08:00–12:20 to avoid intentional recent-page limits.
        for i,(a,b,c) in enumerate(zip(rows,rows[1:],rows[2:]),2):
            if not t("08:00")<=c["time"]+300<=cutoff: continue
            if a["high"]<c["low"]: direction,lo,hi,sign="BULLISH",a["high"],c["low"],1
            elif c["high"]<a["low"]: direction,lo,hi,sign="BEARISH",c["high"],a["low"],-1
            else: continue
            if key=="ticks-missing": continue
            limit=max(D(str(cfg.get("min_price",0))),lo*D(str(cfg.get("min_bps",0)))/10000,
                      D(str(cfg.get("tick_size",0)))*cfg.get("min_ticks",0),
                      atr[i]*D(str(cfg.get("atr_multiple",0))))
            delta=sign*(b["close"]-b["open"])
            if hi-lo<limit or (key=="body" and (delta<=0 or delta<b["open"]*D("0.0001"))): continue
            expected.append([c["time"],direction,float(lo),float(hi),float(atr[i]) if key=="atr" else None])
        calc("FVG-"+key,dict(id="fair_value_gap",fvg=cfg,fvg_delivery={"formation_limit":100}),cutoff,expected)

    for tm in ("04:15","06:40","10:50"):
        block=next(x for x in S["WICK-STRICT-5BPS"]["blocks"] if stamp(x["break"]["available"])==t(tm))
        form=block["break"]
        origin=block["origin"]
        sign=1 if form["direction"]=="BULLISH" else -1
        size=abs(D(form["break"]["close"])-D(form["level"]))
        for key,cfg in (("off",{}),("on",{"allow_choch":True}),("distance",{"allow_choch":True,"min_break":float(size+D("0.00001"))}),
                        ("displacement",{"allow_choch":True,"min_displacement":float(max(D(0),sign*(D(form["break"]["close"])-D(form["break"]["open"])))+D("0.00001"))})):
            expected=[]
            if (form["kind"]!="CHOCH" or cfg.get("allow_choch")) and key in ("off","on"):
                expected=[[stamp(form["break"]["time"]),form["kind"],form["direction"],stamp(origin["time"]),
                           float(origin["low"]),float(origin["high"])]]
            calc("OB-"+key,dict(id="order_blocks",structure={"algorithm_version":2},ob=cfg),t(tm),expected)

    def aggregate(series, step):
        result=[]
        for start,bucket in groupby(series,key=lambda r:r["time"]//step*step):
            bars=list(bucket)
            if [b["time"] for b in bars]!=list(range(start,start+step,300)): continue
            result.append(dict(time=start,open=bars[0]["open"],high=max(r["high"] for r in bars),
                               low=min(r["low"] for r in bars),close=bars[-1]["close"]))
        return result

    multi=market["EURUSD"]
    for base,unit,ref,span,begin in (
            ("M15",900,"H4",14400,t("08:00")),
            ("M15",900,"D1",86400,stamp("2026-11-17T00:00Z")),
            ("H1",3600,"D1",86400,stamp("2026-11-17T00:00Z"))):
        finish=begin+span
        selected=[r for r in multi if begin<=r["time"]<finish+unit]
        derived=aggregate(selected,unit)
        complete=[r for r in derived if r["time"]<finish]
        assert len(complete)==span//unit
        assert complete[0]["time"]==begin and complete[-1]["time"]==finish-unit
        high=max(r["high"] for r in complete)
        low=min(r["low"] for r in complete)
        reference=[float(complete[0]["open"]),float(high),float(low),float(complete[-1]["close"])]
        for cutoff in (finish-unit,finish,finish+unit):
            expect=[[begin,finish,reference,len(complete),float((high+low)/2)]] if cutoff>=finish else []
            calc(f"CRT-{base}-{ref}",dict(id="candle_range_theory",crt={"reference_frame":ref,"reference_start":begin,"market_schedule":fx}),
                 cutoff,expect,derived,base,unit)
        for cutoff in (finish,finish+unit):
            calc(f"CRT-{base}-{ref}-native-unavailable",
                 dict(id="candle_range_theory",crt={"reference_frame":ref,"reference_start":begin,"reference_mode":"native","market_schedule":fx}),
                 cutoff,[],derived,base,unit)
            cases[-1]["expected"]={"detail":"Native CRT requires extended same-source history"}
            cases[-1]["expected_status"]=422
            calc(f"CRT-{base}-{ref}-native-extended",
                 dict(id="candle_range_theory",crt={"reference_frame":ref,"reference_start":begin,"reference_mode":"native",
                      "market_schedule":fx,"history_start":begin,"history_bars":10000}),
                 cutoff,[],derived,base,unit)
            cases[-1]["indeterminate"]="Local archive has M1/M5 candles and lacks required main-frame and native reference partitions"

    for confirmation in (0,1):
        for tm in ("09:00","09:05","09:10","09:30","09:35","13:30"):
            cutoff=t(tm)
            expected=[]
            for x in SMT[f"IND-SMT-R3-C{confirmation}"]:
                if "transitions" not in x or stamp(x["earliest_candidate"])>cutoff: continue
                pivots=[[stamp(p["time"]),float(p[x["field"]])] for p in x["pivots"]]
                states=[["SMT_"+s["state"].upper(),stamp(s["cutoff"])] for s in x["transitions"] if stamp(s["cutoff"])<=cutoff]
                expected.append([x["direction"],"comparison" if x["leader"]=="peer" else x["leader"],pivots,states])
            cfg=dict(timeframe="M5",alignment_bars=0,tolerance_bps=.5,period=3,confirmation_bars=confirmation,replay=True,
                     primary=wire(rows,cutoff,300),comparison=wire(RAW["GBPUSD"],cutoff,300))
            cases.append(dict(case=f"SMT-legacy-{confirmation}",path="/indicators/smt",body=cfg,expected=sorted(expected),cutoff=cutoff))
    cases.append(dict(case="SMT-legacy-missing-peer",path="/indicators/smt",body=dict(cfg,comparison=[]),expected=[],cutoff=cutoff))
    p=HERE/"sealed-expectations.json"
    p.write_text(json.dumps(cases,separators=(",",":"))+"\n",encoding="utf8")
    (HERE/"seal.txt").write_text(sha256(p.read_bytes()).hexdigest()+"\n",encoding="utf8")


if __name__=="__main__":
    prepare()
