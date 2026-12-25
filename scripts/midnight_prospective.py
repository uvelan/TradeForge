"""Score only unseen completed New York weekdays, in order, with frozen training."""
import argparse
from datetime import date, datetime, timedelta, UTC
from hashlib import sha256
import json
from pathlib import Path

from research_backend.app import db, midnight_history
from research_backend.app.midnight_calendar import load_calendar
from research_backend.app.midnight_market import Market, NY, session_for, stamp
from research_backend.app.midnight_neighbours import history
from research_backend.app.midnight_quality_history import model_before
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_forward import checked, compare
from scripts.midnight_learning import FEEDS, canonical, require


def next_day(folder,doc):
    day=date.fromisoformat(doc["first_session"])
    require(stamp(day)>datetime.fromisoformat(doc["registered"]).timestamp()
            and all(str(day)>f["end"] for f in doc["feeds"].values()),"Overlapping forward period")
    chain=sha256(canonical(doc).encode()).hexdigest()
    while True:
        if day.weekday()<5:
            p=folder/(str(day)+".json")
            if not p.exists():
                return day,chain
            entry=json.loads(p.read_bytes())
            require(entry["day"]==str(day) and entry["previous"]==chain,"Broken forward chain")
            chain=sha256(p.read_bytes()).hexdigest()
        day+=timedelta(days=1)


def evaluate(root,broker,source,calendar_path):
    doc,pin,_=checked(root,broker)
    folder=root/"prospective"/broker
    day,previous=next_day(folder,doc)
    now=datetime.now(UTC)
    if now.timestamp()<stamp(day,5)+60:
        print(broker,"pending",day,"05:01 NY")
        return
    require(source is not None and calendar_path is not None,"Provide the broker archive and calendar")
    manifest=(source/"manifest.json").read_bytes()
    archive=json.loads(manifest)
    require(midnight_history.comparison_feed(archive)==FEEDS[broker],"Wrong broker")
    if broker=="brokers-mt5":
        require(archive["broker_clock"]=="Europe/Helsinki","Unexpected MT5 clock")
    require(archive["basis"]=="bid/ask integer 1e-5","Unexpected units")
    rules=rules_for("adaptive")
    calendar=load_calendar(calendar_path)
    freeze=date.fromisoformat(doc["first_session"])
    result=[]
    for symbol in doc["pairs"]:
        # Require the preceding 20 weekday partitions and all warmup dates.
        # Only tick-derived prior-day bars are accepted on this path.
        assessment={f"{symbol}/{day}":dict(status="ticks_only",extra=[])}
        market=Market(source,archive,symbol,rollover=True,verified_minutes=assessment)
        require(len(market.parts)==sum(x["symbol"]==symbol for x in archive["partitions"]),
                "Duplicate archive day")
        d=day
        for _ in range(21):
            require(str(d) in market.parts,"Missing weekday partition "+str(d))
            d-=timedelta(days=1)
            while d.weekday()>4:
                d-=timedelta(days=1)
        q,m,prior=session_for(market,day,"adaptive")
        require(len(q) and q[0,0]<=stamp(day)*1000+60000 and q[-1,0]>=(stamp(day,5)+60)*1000
                and (q[:,1]>0).all() and (q[:,2]>=q[:,1]).all() and (q[1:,0]>=q[:-1,0]).all(),
                "Missing, truncated or invalid quote partition")
        with db.transaction() as conn:
            samples=history(conn,pin,symbol,freeze,rules)
            quality=model_before(conn,pin["id"],symbol,freeze,rules["reference"])
        row=compare(symbol,day,q,m,prior,rules,calendar,samples,quality)
        row["partition"]=market.parts[str(day)]["sha256"]
        result.append(row)
    entry=dict(previous=previous,day=str(day),broker=broker,scored=now.isoformat(),
               quotes=sha256(manifest).hexdigest(),calendar=calendar.digest,sessions=result)
    folder.mkdir(exist_ok=True,parents=True)
    with (folder/(str(day)+".json")).open("x") as f:
        f.write(canonical(entry))
    print(broker,day,"scored")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("broker",choices=FEEDS)
    cli.add_argument("--archive",type=Path)
    cli.add_argument("--calendar",type=Path)
    args=cli.parse_args()
    evaluate(args.root,args.broker,args.archive,args.calendar)
