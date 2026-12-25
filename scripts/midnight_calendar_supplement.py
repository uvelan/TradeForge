"""Merge cached vendor page captures with an existing weekly-export CDX ledger."""
import argparse
from datetime import datetime
from pathlib import Path
import re
from urllib.parse import urlsplit

from scripts.midnight_calendar_acquire import cached_records, fetch, read, write


def indexed(paths, *, pages):
    for path in paths:
        for timestamp, url, digest in read(path):
            parts = urlsplit(url)
            if pages:
                if (parts.scheme != "https" or parts.netloc != "www.forexfactory.com" or
                        parts.path.rstrip("/") != "/calendar" or
                        not re.fullmatch(r"(?:week=(?:this|next|[a-z]{3}\d{1,2}\.\d{4}))?", parts.query)):
                    continue
                kind = "html"
            else:
                match = re.fullmatch(r"/ff_calendar_thisweek\.(csv|json|ics|xml)", parts.path)
                if not match or parts.netloc not in {"nfs.faireconomy.media", "cdn-nfs.faireconomy.media"}:
                    continue
                kind = match[1]
            if not re.fullmatch(r"[A-Z2-7]{32}", digest) or not re.fullmatch(r"\d{14}", timestamp):
                raise ValueError("Invalid CDX identity")
            datetime.strptime(timestamp, "%Y%m%d%H%M%S")
            yield dict(captured=timestamp, url=url, format=kind, cdx_digest=digest)


def supplement(cache, baseline, output, exports, pages):
    def key(r):
        return r["captured"], r["url"], r["format"], r["cdx_digest"]

    old = read(baseline)
    rows = {key(r): {k: r[k] for k in ("captured", "url", "format", "cdx_digest")} for r in old}
    rows.update((key(r), r) for r in indexed(exports, pages=False))
    records = cached_records(cache, [rows[k] for k in sorted(rows)])
    by_key = {key(r): r for r in records}
    if any(by_key[key(r)].get("sha256") != r["sha256"] for r in old if "sha256" in r):
        raise ValueError("Missing or changed original calendar payload")

    # A generic web-page index entry can also be a challenge page or a different
    # date range. Only direct Mementos are candidates. Never infer a page via
    # a matching export digest or remove an unavailable export from the ledger.
    for row in indexed(pages, pages=True):
        candidate = fetch(cache, row, offline=True)
        if "sha256" in candidate:
            by_key[key(row)] = candidate
    write(output, [by_key[k] for k in sorted(by_key)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("cache", "baseline", "output"):
        parser.add_argument(field, type=Path)
    parser.add_argument("--exports", type=Path, nargs="+", default=[])
    parser.add_argument("--pages", type=Path, nargs="+", default=[])
    supplement(**vars(parser.parse_args()))
