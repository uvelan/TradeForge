"""Check the actual bid/ask stream around pending V6 timeouts against native data."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo
from zipfile import ZipFile
import csv
import json
import lzma
import struct

import numpy as np
import pyarrow.parquet as pq

NY = ZoneInfo("America/New_York")
SERVER = ZoneInfo("Europe/Helsinki")
SOURCES = {"MetaQuotes":"brokers-mt5", "Exness":"exness", "Dukascopy":"dukascopy"}


def instant(case, key):
    return datetime.fromisoformat(case["day"]+"T"+case[key]).replace(tzinfo=NY).astimezone(UTC)


def ms(t):
    return round(t.timestamp()*1000)


def bounds(c):
    return instant(c,"confirmed_NY")-timedelta(minutes=1), instant(c,"next_quote_NY")+timedelta(minutes=1)


def points(value):
    n = Decimal(str(value))*100000
    if n <= 0 or abs(n - round(n)) > Decimal('0.000001'):
        raise ValueError("Invalid source price")
    return round(n)


def read_mt5(path, c):
    doc=json.loads(path.read_bytes())
    if doc["server"]!="MetaQuotes-Demo" or doc["case"]!=c["replay"] or doc["pair"]!=c["pair"]:
        raise ValueError("Different capture")
    for t,b,a in doc["ticks"]:
        wall=datetime.fromtimestamp(t//1000,UTC).replace(tzinfo=SERVER)
        yield ms(wall)+t%1000, points(b), points(a)


def read_bi5(path, hour):
    # Raw Dukascopy BI5 records store ask before bid, in integer points for both pairs.
    payload=lzma.decompress(path.read_bytes())
    for offset,ask,bid,_,_ in struct.iter_unpack(">IIIff",payload):
        if offset>=3600000:
            raise ValueError("Invalid hour offset")
        yield ms(hour)+offset, bid, ask


def read_zip(path, c):
    with ZipFile(path) as z:
        name = path.stem+".csv"
        if z.namelist()!=[name]:
            raise ValueError("Wrong archive")
        prefix = ('"exness","'+c["pair"]+'","'+c["day"]+' ').encode()
        with z.open(name) as f:
            if f.readline().strip() != b'"Exness","Symbol","Timestamp","Bid","Ask"':
                raise ValueError("Unexpected source schema")
            for line in f:
                if line.startswith(prefix):
                    _,_,stamp,b,a=line.rstrip().split(b",")
                    yield ms(datetime.fromisoformat(stamp.strip(b'"').decode())), points(b.decode()), points(a.decode())


def source(root, broker, index, c):
    start,end=bounds(c)
    code=c["pair"]
    if broker=="MetaQuotes":
        p=root/f"mt5-{index}.json"
        yield from read_mt5(p,c)
    if broker=="Exness":
        p=root/f"Exness_{code}_{start:%Y_%m}.zip"
        yield from read_zip(p,c)
    if broker=="Dukascopy":
        h=start.replace(minute=0,second=0,microsecond=0)
        while h<end:
            p=root/f"{code}-{h:%Y%m%d%H}.bi5"
            yield from read_bi5(p,h)
            h+=timedelta(hours=1)


def local(history, parts, broker, c):
    p=parts[broker][c['pair'],c['day']]
    path=history/SOURCES[broker]/p["file"]
    if sha256(path.read_bytes()).hexdigest()!=p["sha256"]:
        raise ValueError("Stored daily partition digest changed")
    tab=pq.read_table(path,columns=["ms","bid","ask"])
    if tab.num_rows!=p["rows"]:
        raise ValueError("Stored daily row count changed")
    return np.column_stack([v.to_numpy() for v in tab.columns])


def verify_window(ticks, raw, c):
    start,end=map(ms,bounds(c))
    left,right=ticks[:,0].searchsorted([start,end])
    native=np.array([t for t in raw if start<=t[0]<end],dtype=np.int64)
    if len(native)==0 or np.any(np.diff(native[:,0])<0) or np.any(native[:,2]<native[:,1]) or np.any(native[:,1]<=0):
        raise ValueError("Empty, unordered or invalid source window")
    prev,expiry,nxt=(ms(instant(c,k)) for k in ("last_quote_NY","expires_NY","next_quote_NY"))
    if expiry!=prev+5001 or nxt<expiry or nxt-prev!=int(c["gap_ms"]):
        raise ValueError("Bad timeout metadata")
    idx=native[:,0].searchsorted(expiry)
    if not 0<idx<len(native):
        raise ValueError("Window does not bracket the deadline")
    stored=ticks[left:right]
    return dict(stored_rows=len(stored), native_rows=len(native),
                identical=np.array_equal(stored,native),
                native_previous_ms=int(native[idx-1,0]), native_next_ms=int(native[idx,0]),
                gap_confirmed=bool(native[idx-1,0]==prev and native[idx,0]==nxt),
                native_inside=int(np.sum((native[:,0]>prev)&(native[:,0]<nxt))),
                window_hash=sha256(native.astype("<i8").tobytes()).hexdigest())

def verify(history, prior, captures):
    from scripts.midnight_reference_audit import save
    with (prior/"orders-ticks.csv").open() as f:
        rows=[c for c in csv.DictReader(f) if c["outcome"]=="STALE_QUOTE"]
    if not rows or len({c["replay"] for c in rows}) != len(rows):
        raise ValueError("Missing or duplicated stale case")
    parts={}
    for broker,dirname in SOURCES.items():
        manifest=json.loads((history/dirname/"manifest.json").read_bytes())
        parts[broker]={(r["symbol"],r["day"]):r for r in manifest["partitions"]}
    fresh={r["file"]:r for r in json.loads((captures/"downloads.json").read_bytes())}
    for name,item in fresh.items():
        if sha256((captures/name).read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("Invalid capture "+name)
    current = {}
    for folder in SOURCES.values():
        path=captures/"rerun"/folder
        receipt=json.loads((path/"receipt.json").read_bytes())
        data=(path/"candidates.jsonl").read_bytes()
        if sha256(data).hexdigest()!=receipt["outputs"]["candidates.jsonl"]["sha256"]:
            raise ValueError("Rerun digest mismatch")
        for line in data.splitlines():
            case=json.loads(line)
            if case["first_blocker"]=="STALE_QUOTE":
                current[case["replay"]]=case
    if current.keys() != {c["replay"] for c in rows}:
        raise ValueError("Rerun cancellations changed. Reconcile the ledger first.")
    summary=[]
    hashes={}
    for index,c in enumerate(rows):
        broker=c["broker"]
        capture=captures/f"mt5-{index}.json"
        hashes[capture.name]=sha256(capture.read_bytes()).hexdigest()
        start,end=map(ms,bounds(c))
        streams={}
        for feed in {broker,"MetaQuotes","Dukascopy"}:
            streams[feed]=[row for row in source(captures,feed,index,c) if start<=row[0]<end]
        ticks=local(history,parts,broker,c)
        check=verify_window(ticks,streams[broker],c)
        if broker=="Exness":
            path=f"Exness_{c['pair']}_{c['day'][:7].replace('-','_')}.zip"
            check_hash=parts[broker][c["pair"],c["day"]]["source_sha256"]
            if check_hash!=fresh[path]["sha256"]:
                raise ValueError("Exness source changed")
        case=current[c["replay"]]
        expired=ms(instant(c,"expires_NY"))
        event=case["events"][-1]
        if event["ms"]!=expired or event["max_age_ms"]!=5000 or event["last_quote_ms"]!=expired-5001:
            raise ValueError("Rerun deadline mismatch")
        activation=next(e["ms"] for e in case["events"] if e["state"]=="order")
        last=case["decision_quote"]["ms"]
        for t,bid,ask in streams[broker]:
            if t<activation:
                continue
            if t>=expired:
                break
            if t-last>5000:
                raise ValueError("Earlier timeout")
            if (ask<=case["plan"]["entry"] if c["side"]=="long" else bid>=case["plan"]["entry"]):
                raise ValueError("Executable price while order was fresh")
            last=t
        if last!=expired-5001:
            raise ValueError("Source does not reproduce timeout")
        peer_counts={}
        for peer in ("MetaQuotes","Dukascopy"):
            n=peer.lower()+"_updates"
            peer_counts[n]=None
            if peer==broker:
                continue
            times=[r[0] for r in streams[peer]]
            if not times or times[0]>expired-5001 or times[-1]<expired or any(b<a for a,b in zip(times,times[1:])):
                continue
            peer_counts[n]=sum(expired-5001<t<expired for t in times)
        row=dict(broker=broker,pair=c["pair"],day=c["day"],side=c["side"],
                 last_quote_NY=c["last_quote_NY"],expires_NY=c["expires_NY"],next_quote_NY=c["next_quote_NY"],
                 gap_ms=c["gap_ms"],first_later_touch_NY=c["first_price_touch_NY"],
                 capture_file=capture.name,**check,**peer_counts,replay=c["replay"])
        summary.append(row)
    save(captures/"verified-windows.csv",summary)
    (captures/"terminal-sha256.json").write_text(json.dumps(hashes,indent=2))
    if not all(r["identical"] and r["gap_confirmed"] for r in summary):
        raise ValueError("Discrepancy found, inspect verified-windows.csv")
    print(len(summary),"verified windows")


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prior",type=Path)
    parser.add_argument("captures",type=Path)
    parser.add_argument("--history",type=Path,default=Path("storage/midnight-history"))
    args=parser.parse_args()
    verify(args.history,args.prior,args.captures)
