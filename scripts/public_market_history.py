"""Small public history manifest for the isolated desktop. No broker credentials."""

import csv
import hashlib
import io
from datetime import UTC, datetime, timedelta, timezone
from zipfile import ZipFile

import httpx
from fastapi import HTTPException

from research_backend.app.markets import history
from research_backend.app.markets.contracts import IST, Session

REPOSITORY = "gsidhu/nse-intraday-data"
REVISION = "c95d7f187c2a317ca6a2287148cf10c50a80e928"
# Per-file Git blob IDs at REVISION. Same symbol order on all five dates.
SYMBOLS = ("RELIANCE", "HDFCBANK", "INFY")
PINS = {
    1: (
        "14d4da9a63ea5885651e81a2d162a18781baba8c",
        "63e1133c91171cb1ca2d495b450d2a6ad5864835",
        "152f86e9f7535ec08766845fd6f5aa30c00c946e",
    ),
    2: (
        "c33ddb67efb446f59e49c12569e17ce701b241e5",
        "4e89ead8046ee996088d0269ffb7728f6662f2ca",
        "5c3af25ef94611581a716e9549b281ef1d094a90",
    ),
    3: (
        "164075127de7aa2231ed27bc9f2a46316ebf5100",
        "b018cfea4ae4b88b51b078890ab9411d6bc93a79",
        "fc8e95fb36b92691b6c0ffa6edca516bde8ee483",
    ),
    4: (
        "f136ebcd23ff0a1c6dc053979268b1668903aff9",
        "3667abbc84ea4d0f6b7cb3c460eee752f8d7ab9a",
        "503ca81117212e2743a50cb4dd24725458c5a1b8",
    ),
    5: (
        "c8343993c433259f88f0eb5d5ec290ce555993af",
        "bc64b1d98f935d4901de25ac14f82090ffaa138b",
        "fd4ede9f65cd47227518f709a3bbda9b8447ede8",
    ),
}


FX_REPOSITORY = "riknv/fx-m1-data"
FX_REVISION = "ed332008dbdd9a853229ed57e9e4f062ff48bd93"
FX_PINS = {
    "EURUSD": "21629659cc4ec5773e893789078e008fe781e836",
    "GBPUSD": "151bea2353e988f6f853c1ff229b59b3d1d084b4",
}


def download(client, repository, revision, path, expected, limit):
    url = f"https://raw.githubusercontent.com/{repository}/{revision}/{path}"
    with client.stream("GET", url) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes():
            if len(data)+len(chunk)>limit:
                raise ValueError("Unexpected archive size")
            data.extend(chunk)
    # Match Git's blob identity, then retain an independent SHA-256 receipt.
    git_id = hashlib.sha1(f"blob {len(data)}\0".encode()+data, usedforsecurity=False).hexdigest()
    if git_id != expected:
        raise ValueError(f"Public source changed: {path}")
    return data, {"url":url, "blob":git_id, "sha256":hashlib.sha256(data).hexdigest()}


def equity(client, day, symbol, expected):
    path = f"2021/FEB/{day:02}FEB/{day:02}FEB/{symbol}.txt"
    raw, receipt = download(client, REPOSITORY, REVISION, path, expected, 128*1024)
    receipt["time_basis"] = "IST minute ends assumed and converted to minute opens"
    spec = Session(venue="NSE",symbol=symbol,day=f"2021-02-{day:02}")
    start,end = spec.bounds
    candles = []
    excluded = 0
    for row in csv.reader(io.StringIO(raw.decode("ascii"))):
        if len(row)!=9 or row[:2]!=[symbol, spec.day.replace("-","")]:
            raise ValueError(f"Wrong instrument or day in {path}")
        close = datetime.strptime(row[1]+" "+row[2],"%Y%m%d %H:%M").replace(tzinfo=IST)
        if not start < close <= end:
            excluded+=1
            continue
        opening = close - timedelta(minutes=1)
        if opening != start + timedelta(minutes=len(candles)):
            raise ValueError(f"Missing or duplicated minute in {path}")
        candles.append([opening.isoformat(), *row[3:8]])
    if len(candles)!=375:
        raise ValueError(f"Incomplete regular session in {path}")
    receipt["off_session_excluded"] = excluded
    cutoff = int(end.timestamp()*1000)
    bars = history.normalize(spec,candles,cutoff)
    saved = history.publish(spec,"PUBLIC_NSE_COMMUNITY","TRADE",receipt,bars,cutoff)
    return dict(venue="NSE",symbol=symbol,day=spec.day,id=saved["id"],bars=len(bars),**receipt)


def forex(client, symbol, expected):
    """Read a pinned HistData bid archive without extracting any files to disk."""
    stem = f"DAT_ASCII_{symbol}_M1_2017"
    path = f"{symbol.lower()}/{stem}.zip"
    raw, receipt = download(client, FX_REPOSITORY, FX_REVISION, path, expected, 8*1024*1024)
    receipt["time_basis"] = "HistData fixed UTC-05:00 minute opens converted to UTC"
    receipt["basis"] = "BID"
    receipt["volume"] = "Zero placeholders, unavailable for volume analysis"
    zone = timezone(timedelta(hours=-5))
    days = {f"2017-11-{i}":[] for i in (14,15,16)}
    with ZipFile(io.BytesIO(raw)) as archive:
        members = [m for m in archive.infolist() if m.filename.upper()==stem+".CSV"]
        if len(members)!=1 or members[0].file_size>32*1024*1024:
            raise ValueError(f"Unexpected archive member for {symbol}")
        with archive.open(members[0]) as stream:
            for line in stream:
                if not b"20171113 190000" <= line[:15] < b"20171116 190000":
                    continue
                stamp, *values = line.decode("ascii").strip().split(";")
                when = datetime.strptime(stamp, "%Y%m%d %H%M%S").replace(tzinfo=zone).astimezone(UTC)
                days[when.date().isoformat()].append([when.isoformat(), *values])
    for day, rows in days.items():
        spec = Session(venue="FX", symbol=symbol, day=day)
        cutoff = int(spec.bounds[1].timestamp()*1000)
        bars = history.normalize(spec, rows, cutoff)
        if any(b[5] for b in bars):
            raise ValueError("Unexpected HistData volume field")
        saved = history.publish(spec, "HISTDATA_COMMUNITY", "BID", receipt, bars, cutoff)
        yield dict(venue="FX", symbol=symbol, day=day, id=saved["id"], bars=len(bars),
                   missing=saved["missing"], **receipt)


def load_public():
    with httpx.Client(timeout=15,follow_redirects=False,trust_env=False) as client:
        try:
            records = [equity(client,day,symbol,pin) for day,pins in PINS.items()
                       for symbol,pin in zip(SYMBOLS,pins,strict=True)]
        except (httpx.HTTPError, HTTPException) as exc:
            raise RuntimeError(f"Public NSE import stopped ({exc}). No generated substitute was used.") from None

        for symbol, pin in FX_PINS.items():
            records.extend(forex(client, symbol, pin))

    # The preview remains usable if the additional tick archive is unavailable.
    from research_backend.app.dukascopy_source import Hour, fetch_hour
    unavailable=[]
    for symbol in ("EURUSD","GBPUSD"):
        date = "2025-11-13"
        try:
            result = fetch_hour(Hour(symbol=symbol,day=date,hour=13))
            saved = history.bridge(Session(venue="FX",symbol=symbol,day=date),"DUKASCOPY")
            records.append(dict(venue="FX",symbol=symbol,day=date,id=saved["id"],
                                bars=len(saved["bars"]),ticks=result["quality"]["valid_ticks"],
                                url=result["source_url"],sha256=result["source"]["sha256"]))
        except HTTPException as error:
            unavailable.append(dict(provider="DUKASCOPY", symbol=symbol, day=date,
                                    hour_utc=13, reason=str(error.detail)))
    return records, unavailable
