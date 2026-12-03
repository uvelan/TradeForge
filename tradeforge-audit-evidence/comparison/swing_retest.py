"""Add the six exact first-pivot cutoffs missing from the initial HTTP capture."""
import json
from pathlib import Path
import httpx

base=Path(__file__).resolve().parent
bars=json.loads((base.parent/"analyst/nov13-eurusd-m5-source.json").read_text())
dataset=json.loads((base.parent/"chart/imports.json").read_text())
part=next(p for r in dataset for p in r["candle_datasets"] if r["source"]["day"]=="2026-11-13" and p["symbol"]=="EURUSD" and p["timeframe"]=="M5")
import pyarrow.parquet as pq
from hashlib import sha256
file=base.parents[1]/"storage/research/market"/part["relative_path"]
assert sha256(file.read_bytes()).hexdigest()==part["sha256"]
bars=pq.read_table(file).to_pylist()
rows=[]
with httpx.Client(base_url="http://127.0.0.1:8367/research/api",trust_env=False) as client:
    for cutoff in (1794543900,1794544200,1794544500,1794545100,1794545400,1794545700):
        body=dict(source="DUKASCOPY_SAVED",symbol="EURUSD",timeframe="M5",price_basis="BID",
                  feed_id="dukascopy-web-m1-v1",partitions=[{k:part[k] for k in ("id","sha256")}],
                  load_reference=True,frozen=True,cutoff=cutoff,indicators=[{"id":"swings","period":5}],
                  candles=[dict(time=b["time"],open=b["open"],high=b["high"],low=b["low"],close=b["close"],
                                available_at=b["time"]+300) for b in bars if b["time"]+300<=cutoff])
        res=client.post("/indicators/evaluate",json=body).raise_for_status()
        rows.append(dict(case="IND-SWINGS-P5",cutoff=cutoff,response=res.json()))
(base/"swing-retest.json").write_text(json.dumps(rows))
