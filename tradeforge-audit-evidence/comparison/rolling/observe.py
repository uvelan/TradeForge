"""Replay sealed rolling cases and compare observed release, retention and eviction."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

import httpx

HERE=Path(__file__).resolve().parent
file=HERE/"sealed-expectations.json"
assert sha256(file.read_bytes()).hexdigest()==(HERE/"seal.txt").read_text().strip()
cases=json.loads(file.read_text())
records=[]
with httpx.Client(base_url="http://127.0.0.1:8367/research/api",timeout=45,trust_env=False) as client:
    for case in cases:
        response=client.post("/indicators/evaluate",json=case["body"])
        payload=response.json()
        expected=case["expected"]
        observed=None
        if response.status_code==200:
            result=payload["results"][0]
            for page in ("formations","sweeps","revisions"):
                assert not result["crt_page"][page]["truncated"]
            assert not result["current_crt"]["truncated"]
            forms=result["crt_formations"]
            start={f["reference_id"]:f["reference_start"] for f in forms}
            observed={
                "formations":[{"start":f["reference_start"],"release":f["reference_available_at"],"ohlc":f["reference_ohlc"],
                               "midpoint":f["midpoint"],"constituents":f["constituents"]} for f in forms],
                "evictions":[{"start":e["reference_start"],"release":e["available_at"],"replacement_start":start[e["replacement_reference"]]}
                             for e in result["crt_revisions"] if e["state"]=="EXPIRED" and e["reason"]=="REFERENCE_CAP_REPLACEMENT"],
                "live":sorted(r["reference_start"] for r in result["current_crt"]["items"]),
                "sweeps":result["crt_sweeps"]
            }
            assert len(result["crt_revisions"])==len(observed["evictions"])
        records.append({"case":case["case"],"cutoff_utc":case["cutoff"],"http_status":response.status_code,
                        "expected":expected,"observed":observed,"matched":expected==observed,"response":payload})
(HERE/"observed.json").write_text(json.dumps(records,separators=(",",":"))+"\n",encoding="utf8")
print(Counter((r["case"],r["matched"]) for r in records))
for row in records:
    if not row["matched"]:
        print({k:v for k,v in row.items() if k!="response"})
