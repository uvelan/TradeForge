"""Build the public, offline Journal reference index. Never accepts a saved profile."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import journal_inventory as catalog

INDEX = catalog.APP / "method_index.jsonl"


def generate():
    with TemporaryDirectory(prefix="tf-methods-") as folder, patch.dict(os.environ), patch.dict(sys.modules):
        os.environ.update(TRADEFORGE_STORAGE=folder, TRADEFORGE_DATA_DIR=str(Path(folder)/"research"),
                          LOCALAPPDATA=folder)
        sys.modules["MetaTrader5"] = None
        records = catalog.inventory([*catalog.backend(), *catalog.frontend(), *catalog.topics()])
        from research_backend.app.method_lessons import LESSONS
    sources = {}
    playback = {"source":"research_backend/app/indicator_demo.py"}
    for item in [*records["methods"],*LESSONS.values(),playback]:
        source = item["source"]
        if source not in sources:
            file = (catalog.ROOT/source).resolve()
            if not file.is_relative_to(catalog.ROOT) or file.suffix not in {".py",".ts",".tsx",".mjs",".md"}:
                raise ValueError("Unexpected lesson source")
            sources[source] = hashlib.sha256(file.read_bytes().replace(b"\r\n",b"\n")).hexdigest()
    yield dict(version=1,sources=sources)
    for record in records["methods"]:
        if record["id"].startswith("saved."):
            raise ValueError("Profile metadata cannot enter the public index")
        yield {field:record[field] for field in ("id","label","market","source","settings","version",
                                                 "practice","examples","glossary","digest")
               if record.get(field) not in (None,[],{})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True,
                                separators=(",",":"),allow_nan=False)+"\n" for row in generate())
    if args.check:
        if INDEX.read_text(encoding="utf-8") != output:
            parser.error("Rebuild the Journal index after a source change")
    else:
        INDEX.write_text(output, encoding="utf-8", newline="\n")
    print(output.count("\n")-1,"public Journal methods")


if __name__=="__main__":
    main()
