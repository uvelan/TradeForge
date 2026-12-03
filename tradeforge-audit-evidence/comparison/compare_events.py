"""Compare the two sealed submissions. No API calls or product code imports."""
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from itertools import groupby
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent


def read(file):
    return json.loads((BASE / file).read_text(encoding="utf-8-sig"))


def stamp(iso):
    return int(datetime.fromisoformat(iso).timestamp())


def utc(stamp):
    return datetime.fromtimestamp(stamp, UTC).isoformat()


def px(number):
    if number is not None:
        return round(float(number), 8)


def ohlc(row):
    return tuple(px(row[k]) for k in ("open","high","low","close"))


def by_ohlc(values):
    return tuple(map(px,values))


def iso(row, field):
    return stamp(row[field])


events = read("analyst/event-expectations.json")
structure = read("analyst/structure-expectations.json")
source = read("analyst/nov13-eurusd-m5-source.json")
analysis = []
now = None
case = None


def record(check, expect, observed, truncated=False, why=None):
    outcome = "matched" if expect == observed else "indeterminate" if truncated else "different"
    if why:
        outcome = "indeterminate"
    analysis.append({"case":case,"cutoff":utc(now),"check":check,"outcome":outcome,
                     "expected":expect,"observed":observed,"reason":why or ("page truncated" if outcome=="indeterminate" else None)})


def relate(label, expect, actual, page):
    """Consider identical sets, or a partial returned subset without invented extras."""
    expected = sorted(set(expect))
    observed = sorted(set(actual))
    record(label,expected,observed,page.get("truncated",False) and set(observed)<=set(expected))


def compare_structure(r, spec):
    opts = spec["structure"]
    variant = (opts["price_source"] + "-strict-5bps").upper()
    oracle = structure[variant]
    def piv(x):
        return (x["side"].upper(),iso(x["pivot"],"time"),iso(x,"available"),px(x["price"]),x["label"])
    expected = [piv(x) for x in oracle["pivots"] if iso(x,"available")<=now]
    observed = [(x["side"],x["pivot_time"],x["available_at"],px(x["price"]),x["classification"]) for x in r["pivots"]]
    relate("pivot side, origin, release, price, classification",expected,observed,r["event_page"]["pivots"])
    expected = [(x["kind"],x["direction"],iso(x["break"],"time"),iso(x,"available"),px(x["level"]),iso(x,"pivot_available"))
                for x in oracle["breaks"] if iso(x,"available")<=now and
                (opts["wick_candidates"] or x["kind"] in {"BOS","CHOCH","COUNTERTREND_BREAK"})]
    observed = [(x["type"],x["direction"],x["break_time"],x["available_at"],px(x["level_price"]),x["level_available_at"]) for x in r["breaks"]]
    relate("break kind, direction, break anchor, release, level, level release",expected,observed,r["event_page"]["breaks"])


def fvg(r, mode):
    for direction in ("bullish","bearish"):
        for x in events["IND-FVG"][direction]:
            release=iso(x,"formation")
            if release > now+300:
                continue
            anchor=iso(x,"anchor")
            expect = [(direction.upper(),iso(x["sources"][0],"time"),iso(x["sources"][1],"time"),anchor,release,
                       px(x["low"]),px(x["high"]),tuple(ohlc(s) for s in x["sources"]))] if release<=now else []
            actual = [(y["direction"],y["a_time"],y["b_time"],y["c_time"],y["available_at"],px(y["lower"]),px(y["upper"]),
                       tuple(map(by_ohlc,y["formation_ohlc"]))) for y in r["formations"] if y["c_time"]==anchor]
            page = r.get("fvg_page",r.get("event_page",{}))
            relate("FVG formation at "+x["anchor"],expect,actual,page.get("formations",{}))
            if release>now:
                continue
            def state(v):
                return {"PARTIAL":"PARTIALLY_MITIGATED","UNOBSERVED_GAP_THROUGH":"INVALIDATED"}.get(v,v)
            er=[(iso(y,"cutoff"),state(y["state"]),px(Decimal(y["depth"])*100)) for y in x["revisions"][mode] if iso(y,"cutoff")<=now]
            ar=[(y["available_at"],y["state"],px(y["mitigation_pct"])) for y in r["revisions"] if y["c_time"]==anchor]
            relate("FVG revisions at "+x["anchor"],er,ar,page.get("revisions",{}))
    for x in events["IND-FVG"]["equality_near_misses"]:
        if iso(x,"cutoff") == now:
            record("FVG equality near-miss",[],[a["c_time"] for a in r["formations"] if a["c_time"]==now-300])


def ob(r, cfg):
    target = next(x for x in structure["WICK-STRICT-5BPS"]["blocks"] if x["break"]["available"].endswith("10:50:00Z"))
    release = iso(target["break"],"available")
    mode = target["modes"][cfg["geometry"]+"-"+cfg["mitigation"]]
    anchor = iso(target["break"]["break"],"time")
    expected = [(iso(target["origin"],"time"),ohlc(target["origin"]),px(mode["low"]),px(mode["high"]),
                 anchor,release,"BOS",target["break"]["direction"],px(target["break"]["level"]))] if release<=now else []
    actual = [(x["candidate_time"],by_ohlc(x["candidate_ohlc"]),px(x["lower"]),px(x["upper"]),
               x["break_time"],x["first_visibility_time"],x["break_type"],x["direction"],px(x["level_price"]))
              for x in r["ob_formations"] if x["break_time"]==anchor]
    page=r.get("ob_page",{})
    relate("OB originating bar, boundaries, break, release and direction",expected,actual,page.get("formations",{}))
    er=[(iso(y,"available"),"INVALIDATED" if y["state"]=="gap-through" else y["state"].upper().replace(" ","_"),
         px(Decimal(y["depth"])*100)) for y in mode["revisions"] if iso(y,"available")<=now]
    # The rule publishes first touch and monotone progress. A second
    # observation at the same nonterminal depth has no new revision.
    er=[next(group) for _,group in groupby(er,key=lambda item:item[1:])]
    ar=[(y["available_at"],y["state"],px(y["mitigation_pct"])) for y in r["ob_revisions"] if y["break_time"]==anchor]
    relate("OB lifecycle at "+utc(release),er,ar,page.get("revisions",{}))


def liquidity(r, cfg):
    variant = structure[f'WICK-STRICT-{cfg["equality_bps"]}BPS']
    er, crossings = [], []
    for pool in variant["pools"]:
        side = "BSL" if pool["side"]=="high" else "SSL"
        candidate = False
        for e in pool["events"]:
            at=iso(e,"available")
            if at>now:
                continue
            pivots=[(iso(p["pivot"],"time"),px(p["price"])) for p in pool["pivots"] if iso(p,"available")<=at]
            # Adding a confirmed pivot revises membership and geometry.
            # It does not resolve an earlier interaction candidate.
            state = "SWEEP_CANDIDATE" if candidate and e["state"] == "ACTIVE" else e["state"]
            candidate |= e["state"] == "SWEEP_CANDIDATE"
            item=(at,state,side,min(p[1] for p in pivots),max(p[1] for p in pivots),tuple(pivots))
            er.append(item)
            if e["state"] in {"SWEEP_CANDIDATE","SWEPT","BROKEN"}:
                crossings.append(item)
    def fmt(x):
        return (x["available_at"], x["state"],x["liquidity_side"],px(x["lower"]),px(x["upper"]),
                tuple((p["time"],px(p["price"])) for p in x["constituents"]))
    page=r.get("liquidity_page",r.get("event_page",{}))
    relate("pool release, state, side, boundaries and pivot membership",er,map(fmt,r["pools"]),page.get("pools",{}))
    relate("sweep release, state, side, boundaries and pivot membership",crossings,map(fmt,r["sweeps"]),page.get("sweeps",{}))


def crt(r, cfg):
    x=next(y for y in events["IND-CRT"] if iso(y["reference"],"start")==cfg["reference_start"])
    ref=x["reference"]
    release=iso(x,"release")
    levels=tuple(px(ref[bar][field]) for bar,field in (("open_bar","open"),("high_bar","high"),("low_bar","low"),("close_bar","close")))
    expect=[(iso(ref,"start"),iso(ref,"end"),release,levels,px(x["midpoint"]),ref["bars"])] if release<=now else []
    actual=[(y["reference_start"],y["reference_end"],y["reference_available_at"],by_ohlc(y["reference_ohlc"]),px(y["midpoint"]),y["constituents"])
            for y in r["crt_formations"]]
    relate("CRT HTF boundaries, first availability, OHLC, midpoint and constituent count",expect,actual,r["crt_page"]["formations"])
    interaction=x.get("first_boundary_interaction")
    if interaction:
        at=iso(interaction,"cutoff")
        state=interaction["side"].upper()+("_SWEPT_RECLAIMED" if interaction["state"]=="reclaimed" else "_SWEEP_CANDIDATE")
        if interaction["state"]=="ambiguous": state="AMBIGUOUS"
        expect=[(at,iso(interaction["source"],"time"),state,ohlc(interaction["source"]),px(interaction["penetration"]))] if now>=at else []
        actual=[(y["available_at"],y["observation_time"],y["state"],by_ohlc(y["observation_ohlc"]),px(y.get("penetration")))
                for y in r["crt_sweeps"][:1]]
        relate("CRT first sweep state, cutoff, candle and penetration",expect,actual,r["crt_page"]["sweeps"])


def session(r):
    name=r["id"].split("_",1)[1]
    x=events["IND-LEVELS"][name]
    start,end=iso(x,"start"),iso(x,"end")
    used=[a for a in source if start<=iso(a,"time")<end and iso(a,"time")+300<=now]
    for label,op in (("High",max),("Low",min)):
        expected=[]
        for i,a in enumerate(used):
            t=iso(a,"time")
            expected.append((t,px(op(Decimal(s[label.lower()]) for s in used[:i+1])),t+300,
                             "confirmed" if t+300==end and len(used)==x["expected"] else "provisional",start,end))
        actual=[(a["time"],px(a["value"]),a["available_at"],a["status"],a["reference_start"],a["reference_end"])
                for a in r["series"][label]]
        relate("session rolling "+label,expected,actual,{})


def prior(r,schedule):
    is_day = r["id"]=="previous_day"
    date=utc(now)[:10]
    complete=is_day and date=="2026-11-18" and schedule!="unknown"
    coverage=r["coverage"]
    expected = "COMPLETE" if complete else "UNKNOWN_SCHEDULE" if schedule=="unknown" else None
    if is_day and date=="2026-11-13" and schedule!="unknown":
        expected="MISSING_OPEN_CANDLES"
    if expected is not None:
        record("prior period coverage status",expected,coverage["status"])
    else:
        record("prior period refuses confirmation without complete source",False,coverage["status"]=="COMPLETE")
    date_start=iso({"date":date+"T00:00:00+00:00"},"date")
    segment=coverage["reference_end"]
    for label in ("High","Low"):
        x=events["IND-LEVELS"]["previous_day_nov17"]
        level=px(x[label.lower()+"_bar"][label.lower()])
        expected=[(t,level,t+300,"confirmed") for t in range(date_start,now,300)] if complete else []
        actual=[(a["time"],px(a["value"]),a["available_at"],a["status"])
                for a in r["series"][label] if a["reference_end"]==segment]
        relate("prior period plotted "+label,expected,actual,{})
    if complete or (is_day and date=="2026-11-13"):
        x=events["IND-LEVELS"]["previous_day_nov17" if complete else "previous_day_nov12"]
        record("prior period observed bars",x["bars"],coverage["observed_candles"])
        if schedule!="unknown":
            record("prior period expected bars",x["expected"],coverage["expected_candles"])
        for k in ("high","low"):
            record("prior period independent "+k,px(x[k+"_bar"][k]),px(coverage["candidate_"+k]))


def smt(r):
    if r["availability_mode"]=="STRICT_RECORDED":
        record("strict recorded genuine arrival proof", "arrival data required",
               (r["status"],r["reason"],len(r["events"])),why="archive lacks observed arrival timestamps")
        return
    oracle=events[f'IND-SMT-R3-C{r["confirmation_bars"]}']
    def left_pivots(x):
        return tuple((iso(y,"time"),px(y[x["field"]])) for y in x["pivots"])
    def right_pivots(x):
        return tuple((x["pivots"][leg][role]["time"],px(x["pivots"][leg][role]["price"]))
                     for leg in ("primary","comparison") for role in ("previous","current"))
    expected=[(x["direction"],"comparison" if x["leader"]=="peer" else x["leader"],left_pivots(x),
               tuple(("SMT_"+s["state"].upper(),iso(s,"cutoff")) for s in x["transitions"] if iso(s,"cutoff")<=now))
              for x in oracle if "transitions" in x and iso(x,"earliest_candidate")<=now]
    actual=[(x["direction"],x["leader"],right_pivots(x),
             tuple((s["state"],s["available_at"]) for s in x["revisions"] if s["state"] not in {"SMT_EXPIRED"}))
            for x in r["events"]]
    relate("SMT exact-open pairs and candidate/confirm/invalidation chronology",expected,actual,r["delivery"])


with gzip.open(BASE/"chart/engine-observations.jsonl.gz", "rt", encoding="utf8") as log:
    for line in log:
        row=json.loads(line)
        case,now=row["case"],row["cutoff"]
        r=row["response"]
        if case.startswith("IND-SMT-"):
            smt(r)
            continue
        spec=row["spec"][0]
        r=r["results"][0]
        if case.startswith("IND-STRUCT-"): compare_structure(r,spec)
        if case.startswith("IND-FVG-"): fvg(r,spec["fvg"]["mitigation"])
        if case.startswith("IND-OB-"): ob(r,spec["ob"])
        if case.startswith("IND-LIQ-"): liquidity(r,spec["liquidity"])
        if case.startswith("IND-CRT-"): crt(r,spec["crt"])
        if case.startswith("IND-SESSION_"): session(r)
        if case.startswith("IND-previous_"): prior(r,spec["schedule"]["kind"])

report={}
for row in analysis:
    family = row["case"].split("-")[1]
    report.setdefault(family,Counter())[row["outcome"]]+=1
print(json.dumps(report,indent=2))
(HERE/"matched-cases.jsonl").write_text("".join(json.dumps(r,separators=(",",":"))+"\n" for r in analysis),encoding="utf-8")
(HERE/"counts.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")

