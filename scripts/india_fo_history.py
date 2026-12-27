"""Join historical NSE stock futures to dated cash ISINs for coverage checks only."""
import argparse
import csv
from datetime import date
from hashlib import sha256
import io
import json
from pathlib import Path
import time
from zipfile import BadZipFile, ZipFile

import httpx

from scripts.india_archive import atomic, source
from tradeforge.supervisor_lock import exclusive

UDIFF = date(2024, 7, 8)
BASE = "https://archives.nseindia.com/content/"
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()


def location(day, segment):
    if day >= UDIFF:
        return f"{segment.lower()}/BhavCopy_NSE_{segment}_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
    name = "DERIVATIVES" if segment == "FO" else "EQUITIES"
    month = MONTHS[day.month-1]
    return f"historical/{name}/{day.year}/{month}/{segment.lower()}{day.day:02}{month}{day.year}bhav.csv.zip"


def parse(raw, day, segment):
    with ZipFile(io.BytesIO(raw)) as z:
        name = Path(location(day, segment)).name[:-4]
        # NSE's revised legacy distribution nests the original CSV, e.g. 13 Feb 2023.
        names = {name}
        if day < UDIFF:
            names.add(f"{name[:-4]}_revised.csv/{name}")
        if len(z.namelist()) != 1 or z.namelist()[0] not in names or z.infolist()[0].file_size > 64_000_000:
            raise ValueError("Unexpected NSE archive")
        reader = csv.reader(io.StringIO(z.read(z.namelist()[0]).decode("utf-8-sig")))
        header = next(reader, [])
        modern = day >= UDIFF
        if modern:
            check = [header.index(k) for k in ("TradDt", "Sgmt", "Src")]
            stamp = [str(day), segment, "NSE"]
            kind, symbol = header.index("FinInstrmTp"), header.index("TckrSymb")
        else:
            check = [header.index("TIMESTAMP")]
            stamp = [f"{day.day:02}-{MONTHS[day.month-1]}-{day.year}"]
            symbol = header.index("SYMBOL")
            kind = header.index("INSTRUMENT" if segment == "FO" else "SERIES")
        if segment == "CM":
            series, isin = header.index("SctySrs" if modern else "SERIES"), header.index("ISIN")
        observed = {}
        for row in reader:
            if not row:
                continue
            if len(row) < len(header) - (header[-1] == "") or [row[k].upper() for k in check] != stamp:
                raise ValueError("Unverified exchange date or segment")
            name = row[symbol].strip()
            if segment == "FO":
                if row[kind] == ("STF" if modern else "FUTSTK"):
                    if not name:
                        raise ValueError("Missing underlying")
                    observed[name] = None
            elif row[series] == "EQ" and (not modern or row[kind] == "STK"):
                if name in observed:
                    raise ValueError("Ambiguous cash listing")
                observed[name] = source.sources.Stock(venue="NSE", symbol=name, isin=row[isin].strip()).key
        if not observed:
            raise ValueError("No instruments in exchange report")
        return observed


def join(futures, cash):
    return {symbol: cash.get(symbol) for symbol in sorted(futures)}


def read_report(client, root, day, segment):
    url = location(day, segment)
    path = root/Path(url).name
    if path.exists():
        raw = path.read_bytes()
    else:
        if client is None:
            raise FileNotFoundError(path)
        for attempt in range(3):
            time.sleep(.5 if not attempt else 3**attempt)
            try:
                with client.stream("GET", url) as response:
                    response.raise_for_status()
                    raw = bytearray()
                    for part in response.iter_bytes():
                        if len(raw) + len(part) > 6_000_000:
                            raise ValueError("Oversized exchange file")
                        raw.extend(part)
                break
            except httpx.HTTPStatusError as error:
                if error.response.status_code in (401, 403, 429):
                    raise RuntimeError("NSE denied or limited the request. Collection paused.") from error
                if error.response.status_code < 500 or attempt == 2:
                    raise
            except httpx.TransportError:
                if attempt == 2:
                    raise
    rows = parse(raw, day, segment)
    if not path.exists():
        atomic(path, raw)
    return rows, sha256(raw).hexdigest()


def collect(archive, root, *, offline=False):
    inventory = json.loads((archive/"inventory.json").read_bytes())
    daily = json.loads((archive/"daily.json").read_bytes())
    if daily.keys() != inventory["listings"].keys():
        raise ValueError("Incomplete daily inventory")
    dates = sorted({date.fromisoformat(day) for row in daily.values() for day in row["dates"]})
    if not dates or str(dates[0]) < inventory["start"] or str(dates[-1]) > inventory["end"]:
        raise ValueError("Invalid observation dates")
    # These observations do not establish a complete exchange calendar or pre-open availability.
    summary = dict(expected=len(dates), checked=0, unavailable={}, unmatched=0, outside_snapshot=0,
                   membership_verified=False, training_allowed=False)
    with exclusive(root, "reports"), httpx.Client(base_url=BASE, trust_env=False, timeout=20) as client:
        for day in dates:
            try:
                futures, fo = read_report(None if offline else client, root, day, "FO")
                cash, cm = read_report(None if offline else client, root, day, "CM")
            except (httpx.HTTPError, BadZipFile, ValueError, csv.Error) as error:
                summary["unavailable"][str(day)] = type(error).__name__
                print("Unavailable", day, type(error).__name__, str(error)[:140], flush=True)
                if len(summary["unavailable"]) >= 10 and not summary["checked"]:
                    raise
                continue
            pairs = join(futures, cash)
            record = source.encode(dict(day=str(day), fo_sha256=fo, cm_sha256=cm, symbols=pairs))
            path = root/"dated"/f"{day}.json"
            if path.exists():
                if path.read_bytes() != record:
                    raise ValueError(f"Changed historical receipt for {day}")
            else:
                atomic(path, record)
            summary["checked"] += 1
            summary["unmatched"] += sum(key is None for key in pairs.values())
            summary["outside_snapshot"] += sum(key is not None and inventory["listings"].get(name) != key
                                               for name, key in pairs.items())
            if summary["checked"] % 10 == 0:
                print(day, summary["checked"], "/", len(dates), flush=True)
                atomic(root/"progress.json", source.encode(summary))
        atomic(root/"summary.json", source.encode(summary))
        print(summary, flush=True)
        if summary["unavailable"]:
            raise ValueError("Unverified exchange reports")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("--offline", action="store_true", help="Require cached reports for every date")
    args = parser.parse_args()
    collect(args.archive, args.root, offline=args.offline)
