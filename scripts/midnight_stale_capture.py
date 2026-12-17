"""Read-only source captures for the 114 V6 STALE_QUOTE cases. Never changes the archive."""
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse, csv, json, hashlib, urllib.request, time, lzma
from zipfile import ZipFile

NY = ZoneInfo("America/New_York")

def utc(c, field):
    return datetime.fromisoformat(c["day"]+"T"+c[field]).replace(tzinfo=NY).astimezone(UTC)

def window(c):
    return utc(c,"confirmed_NY")-timedelta(minutes=1), utc(c,"next_quote_NY")+timedelta(minutes=1)

def download(arg):
    out,name,url=arg
    p = out/name
    for attempt in range(3):
        try:
            if not p.exists():
                with urllib.request.urlopen(url,timeout=28) as f:
                    raw=f.read(80000000)
                if name.endswith(".bi5"):
                    data=lzma.decompress(raw)
                    if not data or len(data)%20:
                        raise ValueError("invalid BI5")
                else:
                    import io
                    with ZipFile(io.BytesIO(raw)) as z:
                        if z.namelist()!=[name[:-4]+".csv"] or z.testzip():
                            raise ValueError("invalid ZIP")
                p.write_bytes(raw)
            return dict(file=name,url=url,sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        except Exception as exc:
            why=str(exc)
            time.sleep(1+attempt)
    print(name,why,flush=True)
    return dict(file=name,url=url,error=why)

def public(out,cases):
    files={}
    for c in cases:
        sym=c["pair"]
        a,b=window(c)
        h=a.replace(minute=0,second=0,microsecond=0)
        while h<=b:
            name=f"{sym}-{h:%Y%m%d%H}.bi5"
            files[name]=f"https://www.dukascopy.com/datafeed/{sym}/{h.year}/{h.month-1:02}/{h.day:02}/{h.hour:02}h_ticks.bi5"
            h+=timedelta(hours=1)
        if c["broker"]=="Exness":
            name=f"Exness_{sym}_{a:%Y_%m}.zip"
            files[name]=f"https://ticks.ex2archive.com/ticks/{sym}/{a:%Y/%m}/{name}"
    with ThreadPoolExecutor(5) as pool:
        docs=list(pool.map(download,[(out,n,u) for n,u in files.items()]))
    (out/"downloads.json").write_text(json.dumps(docs,indent=2))
    print(len(docs),sum('error' not in x for x in docs))

def mt5(out,cases):
    import MetaTrader5 as mt
    if not mt.initialize(timeout=10000):
        raise RuntimeError("MT5 not available")
    try:
        if mt.account_info().server!="MetaQuotes-Demo" or not mt.terminal_info().connected:
            raise ValueError("Expected connected MetaQuotes-Demo")
        for i,c in enumerate(cases):
            a,b=window(c)
            left,right=(t.astimezone(ZoneInfo("Europe/Helsinki")).replace(tzinfo=UTC) for t in (a,b))
            # Start at an integral second to avoid boundary truncation.
            rows=mt.copy_ticks_range(c["pair"],left.replace(microsecond=0),right+timedelta(seconds=1),mt.COPY_TICKS_ALL)
            if rows is None or not len(rows):
                print("missing",i,c["day"],mt.last_error(),flush=True)
                continue
            payload=dict(server="MetaQuotes-Demo",pair=c["pair"],day=c["day"],case=c["replay"],
                         ticks=[[int(x["time_msc"]),float(x["bid"]),float(x["ask"])] for x in rows])
            (out/f"mt5-{i}.json").write_text(json.dumps(payload))
    finally:
        mt.shutdown()
    print('MT5',len(list(out.glob("mt5-*.json"))))

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode",choices=["mt5","public"])
    cli.add_argument("prior",type=Path)
    cli.add_argument("out",type=Path)
    args=cli.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    with (args.prior/"orders-ticks.csv").open() as f:
        cases=[row for row in csv.DictReader(f) if row["outcome"]=="STALE_QUOTE"]
    if not cases or any(row["pair"] not in ("GBPUSD","AUDUSD") for row in cases):
        raise ValueError("Unexpected case list")
    (mt5 if args.mode=="mt5" else public)(args.out,cases)
