"""Enumerate saved HTTP history and reconcile it to the existing parity database's session IDs."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from scripts.verify_midnight_operator import server
from scripts.verify_saved_midnight import API, checked, read_lines, write_json


def counts(database):
    tables = ("strategy_midnight_runs", "trades", "plan_versions", "journal_entries",
              "midnight_operator_decisions", "plan_paper_events")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        return {table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in tables}


def check(source, quotes, reference, out):
    with TemporaryDirectory(prefix="midnight-history-") as temp:
        storage = Path(temp)
        database = storage / "research" / "tradeforge.sqlite3"
        database.parent.mkdir()
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src, closing(sqlite3.connect(database)) as dst:
            src.backup(dst)
        receipt = {"code_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                   "kind": "historical saved runs, read-only enumeration",
                   "quote_manifest_sha256": sha256((ROOT / "docs/midnight-fvg/manifest.json").read_bytes()).hexdigest()}
        reference_results = json.loads((reference / "parity.json").read_bytes())["results"]
        results = {}
        with server(ROOT, quotes, storage) as client:
            receipt["counts_before"] = counts(database)
            for name, info in reference_results.items():
                ids = [r[2] for r in read_lines(reference / f"{name}-sessions.jsonl")]
                path = f"{API}/{info['strategy_id']}/midnight-runs"
                query = {"version": info["version"], "paged": True, "limit": 100}
                sizes, cursors, seen = [], [], []
                while True:
                    resp = client.get(path, params=query)
                    page = checked(resp)
                    batch = [row["run_id"] for row in page["items"]]
                    assert not set(batch).intersection(seen) and len(set(batch)) == len(batch)
                    seen.extend(batch)
                    sizes.append(len(batch))
                    if page["next_cursor"] is None:
                        break
                    assert len(batch) == 100 and page["next_cursor"] not in cursors
                    cursors.append(page["next_cursor"])
                    query["cursor"] = page["next_cursor"]
                assert sorted(seen) == sorted(ids) and sizes == [100] * 5 + [22]
                results[name] = dict(strategy_id=info["strategy_id"], version=info["version"], page_sizes=sizes,
                                     continuations=cursors, last_cursor=None, unique_ids=len(set(seen)), missing=0,
                                     extra=0, duplicates=0, sorted_ids_sha256=sha256("\n".join(sorted(seen)).encode()).hexdigest())
            receipt["counts_after"] = counts(database)
        assert receipt["counts_before"] == receipt["counts_after"]
        write_json(out, receipt | {"configurations": results})


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "quotes", "reference", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    args = p.parse_args()
    check(args.source, args.quotes, args.reference, args.out)
