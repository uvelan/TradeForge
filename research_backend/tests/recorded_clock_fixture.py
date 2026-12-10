"""Seed the three reviewed clock cases in the disposable browser app."""
import json
from datetime import UTC,datetime
from hashlib import sha256
from pathlib import Path
from research_backend.app import db
from research_backend.app.smt_history import event_identity, scope_key

SEED=Path(__file__).resolve().parents[2]/"docs/midnight-saved-strategy/mt5-time-review/independent/tradeforge-independent-legacy-61.json"


def seed():
    cases=[]
    for symbol,day,hour,feed in [("EURUSD","2026-12-09",12,"mt5:MetaQuotes-Demo"),
            ("AUDUSD","2026-06-11",13,"mt5:MetaQuotes-Demo"),("NZDUSD","2026-09-02",15,"mt5:undocumented")]:
        e=json.loads(SEED.read_bytes())
        native=int(datetime.fromisoformat(day+f"T{hour}:30:00+00:00").timestamp())
        shift=native-e["confirmed_at"]
        e["observed_at_utc"]=e["alert_recorded_at"]=int(datetime.fromisoformat(day+"T10:30:09+00:00").timestamp())
        for side in ("primary","comparison"):
            e["provenance"][side]["feed_id"]=feed
            for p in e[side].values():
                p["time"]+=shift;p["confirmed_at"]+=shift
            capture=e["capture"][side]
            for b in capture["bars"]:b["time"]+=shift
            capture["sha256"]=sha256(json.dumps(capture["bars"],sort_keys=True).encode()).hexdigest()
        e["confirmed_at"]=native
        e["provenance"]["primary"]["symbol"]=symbol
        for t in e["transitions"]:t["time"]+=shift
        e["id"]="bearish:"+":".join(str(e[s][p]["time"]) for s in ("primary","comparison") for p in ("previous","current"))
        scope=scope_key(e["provenance"],e["rules"])
        key=e["event_key"]=event_identity(scope,e)
        with db.transaction() as cx:
            cx.execute("INSERT OR IGNORE INTO smt_event_history VALUES(?,?,?,?,?)",(key,scope,e["status"],native,json.dumps(e)))
        cases.append(dict(symbol=symbol,key=key,day=day,native=native))
    return cases
