"""Read-only London CISD v1 observation on the pinned 13 November 2026 archive."""
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import sys

import pyarrow.parquet as pq
from research_backend.app.london_setup import evaluate

PINS = {
    "EURUSD": ("6d36dccb1163bec3a3a41dce9667109b139d5c31b8f1f319e207baedee3431ee", "31ff002aed2e30215513334e8ca322cd53d7fb4f399dd37c489b09737ca7a015"),
    "GBPUSD": ("5573dc1388325a1a09d053c0b9a5f01cd625e10de7e0581d8a606cf430000733", "c78281a20c9f23703061a2edb4f70e5288fab22c09d473ab385b1a724ea64aff"),
}


def run(directory):
    lanes = []
    from tradeforge.pg_research import readonly_research
    with closing(readonly_research(directory / "tradeforge.sqlite3")) as db:
        for symbol,(key,digest) in PINS.items():
            relative,registered=db.execute("SELECT relative_path,sha256 FROM datasets WHERE id=? AND symbol=? AND timeframe='M1' AND price_basis='BID' AND feed_id='dukascopy-web-m1-v1'",(key,symbol)).fetchone()
            root=(directory/"market").resolve()
            path=(root/relative).resolve()
            assert path.is_relative_to(root)
            raw=path.read_bytes()
            assert sha256(raw).hexdigest()==registered==digest
            lanes.append({"candles":pq.ParquetFile(BytesIO(raw)).read().to_pylist(),"partitions":[{"id":key,"sha256":digest}]})
    cutoff=int(datetime(2026,11,13,10,15,tzinfo=UTC).timestamp())
    receipt=evaluate(*lanes,cutoff,{"period":3,"tolerance_bps":0.5,"confirmation_bars":1})
    receipt["states"]=dict(Counter(c["state"] for c in receipt["candidates"]))
    print(json.dumps(receipt,indent=2))


if __name__ == "__main__":
    run(Path(sys.argv[1] if len(sys.argv)>1 else "storage/research").resolve())
