"""Capture isolated HTTP responses, then compare to the sealed expectations."""
from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256
import gzip
import json
from pathlib import Path

import httpx

HOME=Path(__file__).resolve().parent
seal=HOME/"sealed-expectations.json"
assert sha256(seal.read_bytes()).hexdigest()==(HOME/"seal.txt").read_text().strip()
cases=json.loads(seal.read_text(encoding="utf8"))


def observed_projection(case,out,cutoff,request):
    section=case.split("-")[0]
    if section=="SMT":
        pivots=lambda x:[[leg[part]["time"],leg[part]["price"]]
                         for leg in (x["primary"],x["comparison"]) for part in ("previous","current")]
        return sorted([e["direction"],e["leader"],pivots(e),[[s["status"],s["time"]] for s in e["transitions"]]]
                      for e in out["events"])
    item=out["results"][0]
    if section=="STRUCT":
        return sorted([x["side"],x["pivot_time"],x["available_at"],x["price"],x["classification"]] for x in item["pivots"])
    if section=="FVG":
        start=int(datetime.fromisoformat("2026-11-13T08:00Z").timestamp())
        return sorted([x["c_time"],x["direction"],x["lower"],x["upper"],x.get("atr_at_formation")] for x in item["formations"]
                      if x["available_at"]>=start)
    if section=="OB":
        return [[x["break_time"],x["break_type"],x["direction"],x["candidate_time"],x["lower"],x["upper"]]
                for x in item["ob_formations"] if x["first_visibility_time"]==cutoff]
    if section=="CRT":
        return [[x["reference_start"],x["reference_available_at"],x["reference_ohlc"],x["constituents"],x["midpoint"]]
                for x in item["crt_formations"]]
    raise ValueError(case)


def normalize(obj):
    if isinstance(obj,float): return round(obj,11)
    if isinstance(obj,list): return [normalize(x) for x in obj]
    return obj


with httpx.Client(base_url="http://127.0.0.1:8367/research/api",timeout=45,trust_env=False) as c:
    observations=[]
    for case in cases:
        r=c.post(case["path"],json=case["body"])
        observations.append({"case":case["case"],"cutoff":case.get("cutoff",case["body"].get("cutoff")),
                             "http_status":r.status_code,"response":r.json()})
with gzip.open(HOME/"observed.jsonl.gz","wt",encoding="utf8") as f:
    for row in observations: f.write(json.dumps(row,separators=(",",":"))+"\n")
comparisons=[]
for case,row in zip(cases,observations):
    cutoff=row["cutoff"]
    status=row["http_status"]
    observed=observed_projection(case["case"],row["response"],cutoff,case["body"]) if status==200 else row["response"]
    expected=case["expected"]
    outcome="matched" if status==case.get("expected_status",200) and normalize(observed)==normalize(expected) else "different"
    if case.get("indeterminate") and observed==[] and outcome=="matched":
        outcome="indeterminate"
    comparisons.append({"case":case["case"],"date":datetime.fromtimestamp(cutoff,UTC).isoformat(),"outcome":outcome,
                        "expected":expected,"observed":observed,"http_status":status,"limitation":case.get("indeterminate")})
(HOME/"results.json").write_text(json.dumps(comparisons,indent=2)+"\n",encoding="utf8")
print(Counter(x["outcome"] for x in comparisons))
for x in comparisons:
    if x["outcome"]!="different": continue
    print(x["case"],x["date"],x["http_status"])
    if isinstance(x["observed"],list):
        print([v for v in normalize(x["expected"]) if v not in normalize(x["observed"])][:3])
        print([v for v in normalize(x["observed"]) if v not in normalize(x["expected"])][:3])
    else: print(x["observed"])
