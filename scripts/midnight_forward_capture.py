"""One read-only post-close capture. No recurring service or trading API calls."""
import argparse
from datetime import date, datetime, timedelta, UTC
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen

from research_backend.app.midnight_history import HISTORY
from research_backend.app.midnight_market import stamp
from scripts.midnight_archive import SYMBOLS
from scripts.midnight_forward import code_hash
from scripts.midnight_forward_report import report
from scripts.midnight_learning import FEEDS, require
from scripts.midnight_prospective import evaluate, next_day
from scripts import midnight_exness, midnight_dukascopy


def read_url(url,limit):
    with urlopen(url,timeout=40) as stream:
        raw=stream.read(limit+1)
        require(0<len(raw)<=limit,"Invalid tick download size")
        return raw


def acquire(broker,day,folder):
    start=day-timedelta(days=30)
    source=folder/"ticks"
    if broker=="brokers-mt5":
        subprocess.run([sys.executable,"-m","scripts.midnight_archive",str(source),
                        "--start",str(start),"--end",str(day)],timeout=480,check=True)
    else:
        cache=folder/"monthly"
        cache.mkdir(parents=True)
        if broker=="dukascopy":
            url="https://huggingface.co/api/datasets/"+midnight_dukascopy.TICK_REPO+"?blobs=true"
            raw=read_url(url,16000000)
            index=json.loads(raw)
            require(index["id"]==midnight_dukascopy.TICK_REPO,"Wrong archive")
            (cache/"expected-value.json").write_bytes(raw)
            index_files={x["rfilename"]:x for x in index["siblings"]}
        month=day.replace(day=1)
        while month>=(start-timedelta(days=8)).replace(day=1):
            for symbol in SYMBOLS:
                if broker=="exness":
                    name=f"Exness_{symbol}_{month:%Y_%m}.zip"
                    url=f"https://ticks.ex2archive.com/ticks/{symbol}/{month:%Y/%m}/{name}"
                    raw=read_url(url,100000000)
                    (cache/name).write_bytes(raw)
                    (cache/(name+".json")).write_text(json.dumps(dict(url=url,digest=sha256(raw).hexdigest(),
                        ts=datetime.now(UTC).isoformat())))
                    if month==day.replace(day=1):
                        ms,_,_=midnight_exness.month_ticks(cache/name,symbol,month)
                        require(ms[-1]>=(stamp(day,5)+60)*1000,"Exness has not published this session")
                else:
                    name=f"{symbol[:3].lower()}_usd/{month:%Y_%m}.parquet"
                    require(name in index_files,"Dukascopy mirror has not published this month")
                    path=cache/"expected-value"/name
                    path.parent.mkdir(exist_ok=True,parents=True)
                    url=f"https://huggingface.co/datasets/{midnight_dukascopy.TICK_REPO}/resolve/{index['sha']}/{name}"
                    payload=read_url(url,160000000)
                    require(sha256(payload).hexdigest()==index_files[name]["lfs"]["sha256"],"Mirror hash mismatch")
                    path.write_bytes(payload)
            month=(month-timedelta(days=1)).replace(day=1)
        builder=midnight_exness if broker=="exness" else midnight_dukascopy
        builder.build(cache,source,start,day)
    return source


def collect(root,day,wait=False):
    doc=json.loads((root/"registration.json").read_bytes())
    require(doc["code"]==code_hash(),"Unregistered policy")
    require(str(day)==doc["first_session"],"This job only captures the first registered session")
    due=stamp(day,5)+300
    if time.time()<due:
        if not wait:
            print("Pending",datetime.fromtimestamp(due,UTC).isoformat())
            return
        require(due-time.time()<=86400,"Outside one-day capture window")
        print("Waiting for",datetime.fromtimestamp(due,UTC).isoformat(),flush=True)
        while time.time()<due:
            time.sleep(min(60,max(0,due-time.time())))
    require(doc["code"]==code_hash(),"Policy changed while waiting")
    results={}
    for broker in FEEDS:
        if next_day(root/"prospective"/broker,doc)[0]!=day:
            results[broker]="already recorded"
            continue
        folder=root/"captures"/broker/datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        try:
            source=acquire(broker,day,folder)
            calendar=HISTORY/broker/"calendar.json"
            evaluate(root,broker,source,calendar)
            results[broker]="scored"
        except Exception as exc:
            results[broker]="pending - "+str(exc)
        print(broker,results[broker],flush=True)
        (root/"capture-status.json").write_text(json.dumps(results,indent=2))
    report(root)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("session",type=date.fromisoformat)
    cli.add_argument("--wait",action="store_true")
    args=cli.parse_args()
    collect(args.root,args.session,args.wait)
