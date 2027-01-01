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
SYMBOLS = ("RELIANCE", "HDFCBANK", "INFY", "AXISBANK", "HINDUNILVR", "ICICIBANK", "ITC", "LT", "SBIN", "TCS")
PINS = {
    1: (
        "14d4da9a63ea5885651e81a2d162a18781baba8c",
        "63e1133c91171cb1ca2d495b450d2a6ad5864835",
        "152f86e9f7535ec08766845fd6f5aa30c00c946e",
        "ff1f50eafcf989389efa1d319ff735eb56c8f512",
        "447385ad1b539e9aeb8d58f2559b4991c033d773",
        "d60a83ab625960692acba31a58548aac1bc4d955",
        "d1a67b1010c4f4456bf648effc425fb165bcd302",
        "e854412ae9fd13c89c8da12962a5e44107811851",
        "83b681f7d60d92612e02975bf7d4805744c77549",
        "c9c841214404c3c2bcbf4af71e4d5b10cf93dbed",
    ),
    2: (
        "c33ddb67efb446f59e49c12569e17ce701b241e5",
        "4e89ead8046ee996088d0269ffb7728f6662f2ca",
        "5c3af25ef94611581a716e9549b281ef1d094a90",
        "44bc1cb0e0b88869c00c90d6b28ebee5626955d5",
        "6a42dc5914949399767f09461b1955e759a08053",
        "58ae69f3450f73bbdcc1cd17972966203986cb8d",
        "05ec159dfeac6dca3cd73622d71023ac0eb28aa7",
        "07df3b7fc82bb3dd90f51e91d3c56fe06e166ecd",
        "6cb41dc67b45fbc09099a1893987349329f864f1",
        "644a2372c7bfe36b540a3cba278a60eeac725126",
    ),
    3: (
        "164075127de7aa2231ed27bc9f2a46316ebf5100",
        "b018cfea4ae4b88b51b078890ab9411d6bc93a79",
        "fc8e95fb36b92691b6c0ffa6edca516bde8ee483",
        "14069f038ef6fcdc36fd2bf02adff8754afc8154",
        "61b31687b64732a99d553bd8d07a60a9be610b8b",
        "6c9063016c8b907352eb35477c874136c010b6c6",
        "4858be1c736a811cddc78b4b57a76c5be6816581",
        "3d20b5c2a3eaada868d9f7c9b083bc2c48e3e423",
        "4fa08592c342b5ef0796f14cdfcb180ae756be11",
        "030e67270abf61411afdad29c19204903540b442",
    ),
    4: (
        "f136ebcd23ff0a1c6dc053979268b1668903aff9",
        "3667abbc84ea4d0f6b7cb3c460eee752f8d7ab9a",
        "503ca81117212e2743a50cb4dd24725458c5a1b8",
        "b55dd462d5a05baf65761470ef65905aff425a22",
        "cb04a2ec0a78d1fe2021d7207afb16f06bcdb5a1",
        "60acf77380c5534d24f1a86fdf9ee25d90d81274",
        "d1e5eb5cbc77fa2ce60f8c5bbd7f97a800082c69",
        "8c0adad9b2687bf3926af570c02b4479f90a1d6c",
        "ecc9716b3fbd229b45d9d26f537b2a9ef55ad3a4",
        "efea6a80e445ace7f4dbc096f901a557fce40d44",
    ),
    5: (
        "c8343993c433259f88f0eb5d5ec290ce555993af",
        "bc64b1d98f935d4901de25ac14f82090ffaa138b",
        "fd4ede9f65cd47227518f709a3bbda9b8447ede8",
        "c610cd240c3758b527d187ed22dc0ee12d29d613",
        "6988f67092e1e8320f998b8d82be9e6d5008b06b",
        "51f6862c649239fb62b2c513df5b7b9c655e34c7",
        "04db93ca1c489105a617fd0f210c365e2619db44",
        "e0f9bb8abd4951bd91bf357126c03b87868136fd",
        "ee94862a0fabcd5a1febba40ddc07e9d6f1d7b26",
        "c0f41cf193bee93631072d8922aa3bddb5a09410",
    ),
}


FX_REPOSITORY = "riknv/fx-m1-data"
FX_REVISION = "ed332008dbdd9a853229ed57e9e4f062ff48bd93"
FX_PINS = {
    "EURUSD": "21629659cc4ec5773e893789078e008fe781e836",
    "USDJPY": "f2b1042423ba7732c955089ef5000cc4945ef593",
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
    return dict(venue="NSE",provider=saved["provider"],basis=saved["basis"],symbol=symbol,day=spec.day,id=saved["id"],bars=len(bars),**receipt)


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
        yield dict(venue="FX", provider=saved["provider"], symbol=symbol, day=day, id=saved["id"], bars=len(bars),
                   missing=saved["missing"], **receipt)


# The provider's index volume aggregates constituents. It is never stock turnover.
INDEX_ARCHIVES = {
    "BANKNIFTY": ("NSE", "technovusin/banknifty-historical-data",
                  "e08646548007ab77bf4ffdfd98a7718e9111fc1e", "90b39e2cd65063580d4c750fa86e0829752715f4"),
    "NIFTY50": ("NSE", "technovusin/nifty50-historical-data",
                "9160009089741cb12427bcdf53f05b2d27292f4f", "2f7d47e68f085caae4b68a84bac8a5ece143a43b"),
    "SENSEX": ("BSE", "technovusin/sensex-historical-data",
               "8c47076dc8cff8db947f9a61243f036edf7e79ef", "1682a5f883056d089941c1b41f613f499d75b492"),
}
INDEX_DAYS = tuple(f"2026-12-{d:02}" for d in (1, 2, 3, 4, 7, 8, 9, 10, 11, 14))
MIRROR = "dcor1/dukascopy-data"
MIRROR_REVISION = "1dc09b1b7d97a4b2650cd2fd779b87793ae68c40"
QUOTE_PINS = {
    "GBPUSD": {
        14: "d44e6e6b34d46a5e391b93885c4b1b4acfcb2e68",
        15: "7124bd749f6fbb629dd6218a44ae715810eedb12",
        16: "65b1f2ee5d6b4cf47c496ec4fc6b60dfb8fe74be",
    },
    "USDJPY": {
        14: "a010dfa985c37b7867fa28ec934ab417925a41b2",
        15: "32a8d1565276fb646c833f895dc9be9d6720e026",
        16: "ad7e23a51b6b9ce167ee29988c89d079869485b4",
    },
}


def index_history(client, symbol):
    venue, repo, revision, pin = INDEX_ARCHIVES[symbol]
    path = f"1min/2026/{symbol}_1min_2026-12.csv"
    raw, receipt = download(client, repo, revision, path, pin, 512*1024)
    receipt.update(time_basis="IST minute opens checked against Unix seconds",
                   volume="Aggregate constituent volume", basis="INDEX",
                   attribution="Copyright (c) 2026 Technovus Solutions")
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    if next(reader, []) != ["Epoch", "Timestamp", "Open", "High", "Low", "Close", "Volume"]:
        raise ValueError(f"Unexpected {symbol} archive columns")
    groups = {day: [] for day in INDEX_DAYS}
    for epoch, stamp, *values in reader:
        local = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=IST)
        day = local.date().isoformat()
        if day not in groups or int(epoch) != int(local.timestamp()):
            raise ValueError(f"Unexpected {symbol} session or timestamp")
        groups[day].append([local.isoformat(), *values])
    for day, rows in groups.items():
        spec = Session(venue=venue, symbol=symbol, day=day)
        start, end = spec.bounds
        cutoff = int(end.timestamp()*1000)
        bars = history.normalize(spec, rows, cutoff)
        if len(bars) != (end-start)//timedelta(minutes=1):
            raise ValueError(f"Incomplete {symbol} session on {day}")
        saved = history.publish(spec, "TECHNOVUS", "INDEX", receipt, bars, cutoff)
        yield dict(venue=venue, provider=saved["provider"], symbol=symbol, day=day, id=saved["id"], bars=len(bars), **receipt)


def mirrored_hour(client, symbol, day, pin, baseline_id):
    from research_backend.app.storage import canonical_ticks, decode_bi5, fold_ticks

    spec = Session(venue="FX", symbol=symbol, day=day)
    start = spec.bounds[0].replace(hour=13)
    # The mirror copies the zero-based Dukascopy month directly into its filename.
    name = f"{start.year}{start.month-1:02}{start.day:02}_{start.hour:02}h_ticks.bi5"
    path = f"data/{symbol}/{symbol}_{name}"
    raw, receipt = download(client, MIRROR, MIRROR_REVISION, path, pin, 512*1024)
    ticks = list(canonical_ticks(decode_bi5(bytes(raw), symbol, start, start.hour), scale=spec.scale))
    candles = fold_ticks(ticks, 1)
    first = int(start.timestamp())*1000
    cutoff = first + 3600000
    rows = [[datetime.fromtimestamp(c["time"], UTC).isoformat(),
             c["open"], c["high"], c["low"], c["close"], c["volume"]] for c in candles]
    bars = history.normalize(spec, rows, cutoff)
    if len(bars) != 60 or bars[0][0] != first:
        raise ValueError(f"Incomplete {symbol} hour on {day}")

    # Cross-check the archive clock independently. Do not fill gaps across providers.
    reference = history.read(baseline_id)
    if (reference["symbol"], reference["day"], reference["basis"], reference["scale"]) != (
            symbol, day, "BID", spec.scale):
        raise ValueError("Incompatible reference prices")
    closes = {b[0]: b[4] for b in reference["bars"]}
    delta = [abs(b[4]-closes[b[0]]) for b in bars if b[0] in closes]
    if len(delta) != 60 or max(delta) > 10:
        raise ValueError(f"Unverified mirror clock or prices for {symbol} on {day}")
    # Keep only the final simultaneous quote at each minute close for display.
    # A difference between independent candle highs would not represent a spread.
    last_ask = {}
    for tick in ticks:
        last_ask[tick["time_ms"]//60000 * 60000] = tick["ask_units"]
    receipt.update(time_basis="UTC quote time, zero-based source month", hour_utc=start.hour,
                   volume="Quote count", basis="BID", ticks=len(ticks), compared_bars=len(delta),
                   max_bid_difference_points=max(delta), compared_with=baseline_id)
    source = dict(receipt, ask_close_units=[last_ask[b[0]] for b in bars])
    saved = history.publish(spec, "DUKASCOPY_MIRROR", "BID", source, bars, cutoff)
    return dict(venue="FX", provider=saved["provider"], symbol=symbol, day=day, id=saved["id"], bars=len(bars), **receipt)


def extra_archives(client, records, unavailable):
    # Keep network outages separate from integrity failures, which must stop preparation.
    for symbol, (venue, repo, _, _) in INDEX_ARCHIVES.items():
        try:
            records.extend(index_history(client, symbol))
        except httpx.HTTPError:
            unavailable.append(dict(provider=repo, venue=venue, symbol=symbol, reason="Index archive unavailable"))
    baseline = {(r["symbol"], r["day"]): r["id"] for r in records if r["venue"] == "FX"}
    for symbol, pins in QUOTE_PINS.items():
        for d, pin in pins.items():
            day = f"2017-11-{d}"
            try:
                records.append(mirrored_hour(client, symbol, day, pin, baseline[symbol, day]))
            except httpx.HTTPError:
                unavailable.append(dict(provider=MIRROR, venue="FX", symbol=symbol, day=day,
                                        hour_utc=13, reason="Quote archive unavailable"))


def public_hour(request):
    from research_backend.app.dukascopy_source import download, fetch_hour
    from research_backend.app.historical_import import import_bi5
    try:
        return fetch_hour(request)
    except HTTPException as exc:
        if exc.status_code not in (404, 502, 504):
            raise
    # Fixed public preview only. Reuse the bounded transport and BI5 parser.
    start = datetime.fromisoformat(request.day).replace(tzinfo=UTC)
    url = (f"https://www.dukascopy.com/datafeed/{request.symbol}/{start.year:04}/"
           f"{start.month-1:02}/{start.day:02}/{request.hour:02}h_ticks.bi5")
    try:
        raw = download(url)
        return dict(import_bi5(raw, request.symbol, start, request.hour), source_url=url, live=False)
    except (httpx.HTTPError, ValueError, HTTPException):
        raise HTTPException(502, "Both Dukascopy archive paths unavailable or invalid") from None


def load_public(*, include_optional_hours=True):
    unavailable = []
    with httpx.Client(timeout=15,follow_redirects=False,trust_env=False) as client:
        try:
            records = [equity(client,day,symbol,pin) for day,pins in PINS.items()
                       for symbol,pin in zip(SYMBOLS,pins,strict=True)]
        except (httpx.HTTPError, HTTPException) as exc:
            raise RuntimeError(f"Public NSE import stopped ({exc}). No generated substitute was used.") from None

        for symbol, pin in FX_PINS.items():
            records.extend(forex(client, symbol, pin))
        extra_archives(client, records, unavailable)

    if not include_optional_hours:
        return records, unavailable

    # The preview remains usable if the additional tick archive is unavailable.
    from research_backend.app.dukascopy_source import Hour
    for symbol in ("EURUSD","GBPUSD"):
        date = "2025-11-13"
        try:
            result = public_hour(Hour(symbol=symbol,day=date,hour=13))
            saved = history.bridge(Session(venue="FX",symbol=symbol,day=date),"DUKASCOPY")
            records.append(dict(venue="FX",symbol=symbol,day=date,id=saved["id"],
                                provider=saved["provider"],basis=saved["basis"],hour_utc=13,
                                bars=len(saved["bars"]),ticks=result["quality"]["valid_ticks"],
                                url=result["source_url"],sha256=result["source"]["sha256"]))
        except HTTPException as error:
            unavailable.append(dict(provider="DUKASCOPY", venue="FX", symbol=symbol, day=date,
                                    hour_utc=13, reason=str(error.detail)))
    return records, unavailable
