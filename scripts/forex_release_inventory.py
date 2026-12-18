"""Inventory genuine paired M1 and executable EURUSD observations in a local research store."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sqlite3

import pyarrow.parquet as pq

from research_backend.app.london_setup import evaluate, session_window


def inventory(root):
    days = defaultdict(dict)
    quotes = []
    from tradeforge.pg_research import readonly_research
    with closing(readonly_research(root / "tradeforge.sqlite3")) as db:
        db.row_factory = sqlite3.Row
        selection = db.execute("""SELECT * FROM datasets WHERE provider='DUKASCOPY' AND (
            (kind='candles' AND symbol IN ('EURUSD','GBPUSD') AND timeframe='M1'
             AND feed_id='dukascopy-web-m1-v1' AND price_basis='BID') OR
            (kind='ticks' AND symbol='EURUSD' AND feed_id='dukascopy-bi5-v2'))
            ORDER BY first_time,id""")
        for row in selection:
            market = (root / "market").resolve()
            path = (market / row["relative_path"]).resolve()
            path.relative_to(market)
            payload = path.read_bytes()
            if sha256(payload).hexdigest() != row["sha256"]:
                raise ValueError("Archive checksum mismatch: "+row["id"])
            records = pq.read_table(BytesIO(payload)).to_pylist()
            pin = {k:row[k] for k in ("id","sha256","symbol","timeframe","price_basis","feed_id","first_time","last_time")}
            if row["kind"] == "ticks":
                quotes.append(dict(pin, count=len(records), first_ms=records[0]["time_ms"],last_ms=records[-1]["time_ms"]))
                continue
            day = row["first_time"][:10]
            if row["symbol"] in days[day]:
                raise ValueError("Overlapping partitions require a separate inventory: "+row["id"])
            days[day][row["symbol"]] = {"partitions":[pin],"candles":records}
    output=[]
    for day, lanes in sorted(days.items()):
        if set(lanes) != {"EURUSD","GBPUSD"}:
            output.append({"date":day,"missing":sorted({"EURUSD","GBPUSD"}-lanes.keys())})
            continue
        primary,peer=lanes["EURUSD"],lanes["GBPUSD"]
        left,right=({bar["time"] for bar in lane["candles"]} for lane in (primary,peer))
        _,end=session_window(int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp())+43200)
        result=evaluate(primary,peer,end,dict(period=3,tolerance_bps=0.5,confirmation_bars=1))
        output.append(dict(date=day,primary=primary["partitions"][0],peer=peer["partitions"][0],
                           primary_count=len(left),peer_count=len(right),paired_count=len(left&right),
                           candidate_counts=dict(Counter(c["state"] for c in result["candidates"])),
                           london_window=result["window"],missing_paired_opens=sorted(set(range(result["window"][0]-60,end,60))-(left&right))))
    return {"source":"registered Dukascopy Parquet; modeled nominal close for BID candles", "dates":output,"quote_partitions":quotes}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("research",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    args.output.write_text(json.dumps(inventory(args.research.resolve()),indent=2)+"\n",encoding="utf8")
