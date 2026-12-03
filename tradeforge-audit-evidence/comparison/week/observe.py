"""Compare reported weekly values and gates to sealed raw-candle expectations."""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

import httpx

HERE=Path(__file__).resolve().parent
file=HERE/"sealed-expectations.json"
assert sha256(file.read_bytes()).hexdigest()==(HERE/"seal.txt").read_text().strip()
cases=json.loads(file.read_text())
reference=int(datetime.fromisoformat("2026-11-16T00:00Z").timestamp())
results=[]
with httpx.Client(base_url="http://127.0.0.1:8367/research/api",timeout=45,trust_env=False) as c:
    for case in cases["cases"]:
        r=c.post("/indicators/evaluate",json=case["request"])
        response=r.json()
        expected=case["expected"]
        row={"symbol":case["request"]["symbol"],"mode":case["mode"],"cutoff":case["cutoff"],
             "http_status":r.status_code,"expected":expected,"response":response}
        if r.status_code==200:
            x=response["results"][0]
            coverage=x["coverage"]
            observed={
                "confirmed_coverage":([coverage[k] for k in ("expected_candles","observed_candles","candidate_high","candidate_low","available_at")]
                                       if coverage["status"]=="COMPLETE" and coverage["reference_end"]==reference else None),
                "target_reference_status":coverage["status"] if coverage["reference_end"]==reference else None,
                "target_lines":{
                    key:[[v["time"],v["value"],v["available_at"]] for v in x["series"][key] if v["reference_end"]==reference]
                    for key in ("High","Low")
                }
            }
            row["observed"]=observed
            def round_prices(value):
                if isinstance(value,float):
                    return round(value,8)
                if isinstance(value,list):
                    return [round_prices(v) for v in value]
                if isinstance(value,dict):
                    return {k:round_prices(v) for k,v in value.items()}
                return value
            row["matched"]=round_prices(expected)==round_prices(observed)
        results.append(row)
(HERE/"observed.json").write_text(json.dumps(results,separators=(",",":"))+"\n",encoding="utf8")
for row in results:
    print(row["symbol"],row["mode"],row["cutoff"],row["http_status"],row.get("matched"),
          None if row.get("matched") else row.get("observed",row["response"]))
