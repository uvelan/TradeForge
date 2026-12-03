"""Independently calibrate MT5 timestamp labels and seal the prior-week case."""
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from statistics import correlation
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/"tradeforge-audit-evidence/analyst"))
from oracle import read_market, stamp, utc

m,_=read_market()
imports=json.loads((HERE/"mt5-imports.json").read_text())
week_start=stamp("2026-11-09T00:00Z")
week_end=week_start+7*86400
utc_sunday_open=week_start-7200
utc_friday_close=week_end-50*3600
assert utc(utc_friday_close).endswith("13T22:00:00Z")
calibration, cases = [], []
for pair in imports:
    if pair["status"]!=200:
        continue
    raw={r["time"]:r for r in pair["rows"]}
    verified={x["time"]+300:float(x["close"]) for x in m[pair["symbol"]] if (x["time"]+300)%3600==0}
    candidates=[]
    for shift in range(-4,5):
        joined=[
            (p-verified[t-3600],raw[t-3600+shift*3600]["close"]-raw[t-7200+shift*3600]["close"])
            for t,p in verified.items() if t-3600 in verified and t-3600+shift*3600 in raw and t-7200+shift*3600 in raw
        ]
        candidates.append(dict(label_offset_hours=shift,pairs=len(joined),hourly_close_return_r=correlation(*zip(*joined))))
    selected=max(candidates,key=lambda p:p["hourly_close_return_r"])
    assert selected["label_offset_hours"]==2 and selected["hourly_close_return_r"]>.99
    normalized={t-7200:{**r,"time":t-7200} for t,r in raw.items()}
    expected_grid=list(range(utc_sunday_open,utc_friday_close,3600))
    observed_grid=[t for t in normalized if utc_sunday_open<=t<utc_friday_close]
    assert observed_grid==expected_grid and len(expected_grid)==120
    assert not [t for t in normalized if utc_friday_close<=t<week_end-7200]
    assert not [t for t in normalized if week_start-2*86400<=t<utc_sunday_open]
    # Monday-to-Monday UTC includes the next FX session's first two
    # Sunday evening opens. The prior full FX session alone is a different range.
    prior_grid=[*range(week_start,utc_friday_close,3600), *range(week_end-7200,week_end,3600)]
    prior=[normalized[t] for t in range(week_start,week_end,3600) if t in normalized]
    assert [r["time"] for r in prior]==prior_grid and len(prior)==120
    hi=max(prior,key=lambda r:Decimal(str(r["high"])))
    lo=min(prior,key=lambda r:Decimal(str(r["low"])))
    calibration.append({"symbol":pair["symbol"],"id":pair["id"],"sha256":pair["sha256"],"price_basis":pair["price_basis"],
                        "candidate_offsets":candidates,"selected":selected,"full_session_rows":120,
                        "raw_timestamp_domain_in_product":"UNKNOWN_TIMESTAMP_DOMAIN","first_normalized_open":utc(observed_grid[0]),
                        "last_normalized_open":utc(observed_grid[-1]),"previous_utc_week_expected_rows":120,
                        "high":hi,"low":lo,"reference_start":utc(week_start),"reference_end":utc(week_end)})
    for mode,series in (("as-imported",raw),("utc-normalized",normalized)):
        for at in (week_end-3600, week_end, week_end+3600,week_end+7200):
            req=dict(source="MT5_SAVED",symbol=pair["symbol"],timeframe="H1",price_basis=pair["price_basis"],
                     feed_id=pair["feed_id"],frozen=True,cutoff=at,load_reference=False,
                     indicators=[{"id":"previous_week","schedule":{"kind":"forex_weekly"}}],
                     candles=[dict(r,available_at=t+3600) for t,r in series.items() if week_start<=t and t+3600<=at])
            seen=max(0,(at-week_end)//3600)
            expected={
                "confirmed_coverage":([120,120,hi["high"],lo["low"],week_end]
                                       if mode=="utc-normalized" and at>=week_end else None),
                "target_reference_status":("COMPLETE" if mode=="utc-normalized" else "SCHEDULE_MISMATCH") if at>=week_end else None,
                "target_lines":{"High":[[week_end+i*3600,hi["high"],week_end+(i+1)*3600] for i in range(seen)] if mode=="utc-normalized" else [],
                                "Low":[[week_end+i*3600,lo["low"],week_end+(i+1)*3600] for i in range(seen)] if mode=="utc-normalized" else []}
            }
            cases.append({"mode":mode,"cutoff":utc(at),"request":req,"expected":expected})
metadata={"calibration":calibration,"cases":cases}
out=HERE/"sealed-expectations.json"
out.write_text(json.dumps(metadata,separators=(",",":"))+"\n",encoding="utf8")
(HERE/"seal.txt").write_text(sha256(out.read_bytes()).hexdigest()+"\n",encoding="utf8")
for r in calibration:
    print(r["symbol"],r["high"]["high"],utc(r["high"]["time"]),r["low"]["low"],utc(r["low"]["time"]))

# Only inspect manifest identity and market scope. No candle contents, sessions,
# account details or journal state are read.
summaries=[]
for path in sorted((ROOT/"storage").rglob("tradeforge.sqlite3")):
    if ".t10-worktrees" in path.parts:
        continue
    try:
        with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1",uri=True) as db:
            tables={r[0] for r in db.execute("select name from sqlite_master where type='table'")}
            if "arrival_manifests" not in tables:
                continue
            rows=db.execute("""SELECT id,json_extract(payload,'$.provider'),json_extract(payload,'$.symbol'),
                json_extract(payload,'$.timeframe'),json_extract(payload,'$.price_basis'),
                json_extract(payload,'$.start'),json_extract(payload,'$.end')
                FROM arrival_manifests""").fetchall()
            indexes=db.execute("""SELECT COUNT(*),MIN(candle_open),MAX(candle_open) FROM arrival_observations
                WHERE provider='DUKASCOPY' AND feed_id='dukascopy-web-m1-v1' AND symbol in ('EURUSD','GBPUSD')
                AND price_basis='BID' AND timeframe='M5'
                AND candle_open>=? AND candle_open<?""",(stamp("2026-11-13T00:00Z"),stamp("2026-11-13T22:00Z"))).fetchone()
        summaries.append({"catalog":str(path.relative_to(ROOT)),"metadata_rows":len(rows),
                          "matched_window_observations":indexes[0],"manifests":[dict(zip(
                          ("id","provider","symbol","timeframe","price_basis","start","end"),r)) for r in rows]})
    except sqlite3.Error as ex:
        summaries.append({"catalog":str(path.relative_to(ROOT)),"unreadable":type(ex).__name__})
(HERE/"arrival-metadata.json").write_text(json.dumps(summaries,indent=2)+"\n",encoding="utf8")
print("Catalogs",len(summaries),"manifest metadata rows",sum(r.get("metadata_rows",0) for r in summaries),
      "exact-window arrivals",sum(r.get("matched_window_observations",0) for r in summaries))
