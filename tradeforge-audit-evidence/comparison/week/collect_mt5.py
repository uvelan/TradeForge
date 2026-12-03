"""Read-only MT5 historical collection via the normal isolated import route."""
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pyarrow.parquet as pq
from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0,str(ROOT))
OUT = HERE/"mt5-imports.json"


with TemporaryDirectory(prefix="tradeforge-week-audit-") as temp:
    os.environ["TRADEFORGE_STORAGE"]=temp
    os.environ["TRADEFORGE_DATA_DIR"]=str(Path(temp)/"research")
    from research_backend.app.main import app
    import sqlite3

    with TestClient(app) as client:
        # Market discovery takes only symbol descriptors. Account details never leave the adapter.
        catalog=client.get("/api/market/symbols").json()
        symbols=catalog.get("symbols",[]) if isinstance(catalog,dict) else catalog
        if not isinstance(symbols,list):
            symbols=[]
        names=[x["name"] for x in symbols if isinstance(x,dict) and "name" in x]
        choices=set(["EURUSD","GBPUSD"])
        for pair in ("EURUSD","GBPUSD","USDJPY"):
            matching=[n for n in names if n.upper().startswith(pair)]
            choices.update(sorted(matching,key=len)[:2])
        receipt=[]
        for symbol in sorted(choices):
            response=client.post("/api/market/import/mt5",json={"symbol":symbol,"timeframe":"H1","limit":1000})
            result={"status":response.status_code,"symbol":symbol,"timeframe":"H1"}
            if response.status_code==200:
                d=response.json()
                file=Path(temp)/"research"/"market"/d["relative_path"]
                assert sha256(file.read_bytes()).hexdigest()==d["sha256"]
                rows=pq.ParquetFile(file).read().to_pylist()
                with closing(sqlite3.connect(Path(temp)/"research"/"tradeforge.sqlite3")) as db:
                    basis,feed_id=db.execute("select price_basis,feed_id from datasets where id=?",(d["id"],)).fetchone()
                scope={k:d[k] for k in ("id","sha256")}
                scope.update(provider="MT5",price_basis=basis,feed_id=feed_id)
                result.update(scope,rows=rows)
            elif "Symbol unavailable" in response.text:
                result["reason"]="Symbol unavailable"
            else:
                result["reason"]="MT5 history unavailable or unsupported. Raw adapter error withheld."
            receipt.append(result)
        OUT.write_text(json.dumps(receipt,separators=(",",":"))+"\n",encoding="utf8")
        for r in receipt:
            b=r.get("rows",[])
            print(r["symbol"],r["status"],r.get("price_basis"),len(b),
                  tuple(datetime.fromtimestamp(e["time"],UTC).isoformat() for e in (b[0],b[-1])) if b else r["reason"])

