"""Acquire original weekly Forex Factory exports with exact CDX and Memento verification."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from hashlib import sha1, sha256
import json
from pathlib import Path
from time import sleep
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def get(url):
    request = Request(url, headers={"User-Agent": "TradeForge historical research / public archive verification"})
    with urlopen(request, timeout=25) as response:
        return response.read(), response.geturl(), response.headers


def write(path, value):
    path.write_bytes((json.dumps(value, indent=2, sort_keys=True) + "\n").encode())


def read(path):
    return json.loads(path.read_bytes())


def index_rows(path, start="20251124", end=None):
    end = end or datetime.now(UTC).strftime("%Y%m%d")
    if datetime.strptime(start, "%Y%m%d") > datetime.strptime(end, "%Y%m%d"):
        raise ValueError("Archive start follows end")
    if path.exists():
        return read(path)
    records = set()
    for kind in ("xml", "json", "csv", "ics"):
        base = f"nfs.faireconomy.media/ff_calendar_thisweek.{kind}"
        url = "https://web.archive.org/cdx/search/cdx?" + urlencode({
            "url": base+"?*", "from": start, "to": end,
            "filter": "statuscode:200", "fl": "timestamp,original,digest", "output": "json"})
        for timestamp, original, digest in json.loads(get(url)[0])[1:]:
            if original.split("?")[0] in ("https://" + base, "http://" + base):
                records.add((timestamp, original, digest, kind))
    rows = [dict(captured=t, url=u, cdx_digest=d, format=f) for t,u,d,f in sorted(records)]
    write(path, rows)
    return rows


def matches(data, record):
    return base64.b32encode(sha1(data).digest()).decode() == record["cdx_digest"]


def fetch(cache, row, *, offline=False):
    name = row["captured"]+"-"+row["cdx_digest"]+"."+row["format"]
    target = cache/name
    receipt = cache/(name+".receipt.json")
    replay = "https://web.archive.org/web/"+row["captured"]+"id_/"+row["url"]
    errors = []
    if target.exists() and receipt.exists():
        data, details = target.read_bytes(), read(receipt)
        if not matches(data,row) or parsedate_to_datetime(details["memento"]).strftime("%Y%m%d%H%M%S") != row["captured"]:
            raise ValueError("Local cache does not match capture: "+name)
    elif offline:
        return row | dict(error="No verified payload in this cache", archive=replay,
                          retrieved_utc=datetime.now(UTC).isoformat(timespec="seconds"))
    else:
        for modifier in ("id_", "im_", "id_", "if_", "id_"):
            url = "https://web.archive.org/web/"+row["captured"]+modifier+"/"+row["url"]
            try:
                data, final, headers = get(url)
                memento = headers.get("Memento-Datetime","")
                if parsedate_to_datetime(memento).strftime("%Y%m%d%H%M%S") != row["captured"]:
                    raise ValueError("Memento differs from requested capture")
                if not matches(data,row):
                    raise ValueError("Raw bytes differ from CDX/WARC payload digest")
                details = dict(retrieved_utc=datetime.now(UTC).isoformat(timespec="seconds"), final=final, memento=memento)
                target.write_bytes(data)
                write(receipt,details)
                break
            except (ValueError, OSError, TypeError) as exc:
                errors.append(modifier+": "+str(exc))
                sleep(1)
        else:
            return row | dict(error=errors, archive=replay, retrieved_utc=datetime.now(UTC).isoformat(timespec="seconds"))
    return row | details | dict(file=name, sha256=sha256(data).hexdigest(), bytes=len(data), archive=replay)


def cached_records(cache, rows):
    """Build a complete ledger, including unavailable revisions, without network access."""
    results = []
    for row in rows:
        results.append(fetch(cache, row, offline=True))
    return corroborate(results)


def corroborate(results):
    # Only a directly verified same-format Memento can witness a CDX digest.
    # Preserve the original capture timestamp, including for inaccessible revisions.
    witnesses = {(r["format"], r["cdx_digest"]): r for r in results if "sha256" in r and "memento" in r}
    for n, record in enumerate(results):
        witness = witnesses.get((record["format"], record["cdx_digest"]))
        if "sha256" not in record and witness:
            results[n] = record | dict(file=witness["file"], sha256=witness["sha256"], bytes=witness["bytes"],
                                       attestation="Exact CDX capture digest corroborated by identical raw Memento",
                                       witness=witness["archive"], retrieved_utc=witness["retrieved_utc"])
    return results


def acquire(cache, out, before=None, *, cached_only=False, start="20251124", end=None):
    cache.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    end = end or datetime.now(UTC).strftime("%Y%m%d")
    index = out/f"archive-index-{start}-{end}.json"
    if cached_only and not index.is_file():
        raise ValueError("Cached-only reconstruction requires the complete CDX index for these dates")
    rows = index_rows(index, start, end)
    if before:
        rows = [r for r in rows if r["captured"] < before]
    if cached_only:
        results = cached_records(cache, rows)
    else:
        with ThreadPoolExecutor(max_workers=4) as workers:
            results = list(workers.map(lambda row: fetch(cache,row),rows))
        if not before:
            corroborate(results)
    if not before:
        write(out/"acquisition.json",results)
    print(f"{len(results)} indexed captures, {sum('sha256' in r for r in results)} exact payloads")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--before", help="Preload missing early raw payloads without replacing the full acquisition receipt")
    parser.add_argument("--cached-only", action="store_true", help="Rebuild from a saved CDX index and verified cache without network access")
    parser.add_argument("--start", default="20251124", help="First CDX capture date (YYYYMMDD)")
    parser.add_argument("--end", help="Last CDX capture date (YYYYMMDD), defaults to UTC today")
    acquire(**vars(parser.parse_args()))
