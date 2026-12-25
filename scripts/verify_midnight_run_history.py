"""Create genuine saved sessions and verify their reachability in Chromium against an isolated checkout."""
import argparse
from contextlib import closing
from datetime import date, timedelta
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile

from scripts.verify_midnight_operator import server
from scripts.verify_saved_midnight import API, ROOT, checked, write_json
from scripts.verify_saved_midnight_browser import FRONTEND, frontend_preview

KNOWN_CASE = "9943bf8fd1e2e68f4cf1"


def seed(cli):
    template = next(t["definition"] for t in checked(cli.get(API + "/templates")) if t["id"] == "midnight-fvg")
    name = "June 8 run history"
    strategy = checked(cli.post(API, json={**template, "name": name}))
    path = f"{API}/{strategy['strategy_id']}"
    endpoint = path + "/midnight-runs"
    selections = [("GBPUSD", "2026-06-08")]
    day = date(2025, 12, 1)
    while len(selections) < 101:
        if day.weekday() < 5:
            selections += [(pair, str(day)) for pair in ("AUDUSD", "GBPUSD")]
        day += timedelta(days=1)
    ids = []
    for pair, session in selections:
        entry = checked(cli.post(endpoint, json={"symbol": pair, "day": session, "version": 1}))
        ids.append(entry["run_id"])
        if len(ids) == 1:
            target = next(c for c in entry["cases"] if c["id"] == KNOWN_CASE)
            assert target["first_blocker"] == "INSUFFICIENT_REWARD"
    assert len(set(ids)) == len(ids) == 101
    # A second, empty version makes stale page and version isolation observable.
    changed = {k: v for k, v in template.items() if k not in ("effective_configuration", "input_pin")}
    checked(cli.post(path + "/revisions", json={"expected_version": 1, "definition": {**changed, "name": name, "variant": "baseline"}}))
    return {"strategy_id": strategy["strategy_id"], "name": name, "version": 1, "ids": ids,
            "target": ids[0], "case": KNOWN_CASE, "at": target["inspect_at"], "replay": target["strategy_replay"]}


def counts(storage):
    tables = ("strategy_midnight_runs", "trades", "journal_entries", "plan_paper_events", "midnight_operator_decisions")
    uri = (storage / "research/tradeforge.sqlite3").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables}


def verify(data, out, reviewed):
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("Choose a fresh output directory")
    with tempfile.TemporaryDirectory(prefix="tf-run-history-") as tmp:
        storage = Path(tmp)
        with server(ROOT, data, storage) as cli:
            seeded = seed(cli)
            path = f"{API}/{seeded['strategy_id']}/midnight-runs"
            largest = checked(cli.get(path, params={"version": 1, "limit": 100}))
            assert len(largest) == 100 and seeded["target"] not in {r["run_id"] for r in largest}
            direct = cli.get(path + "/" + seeded["target"])
            assert direct.status_code == 200 and direct.json()["run_id"] == seeded["target"]
            write_json(out / "seed.json", {**seeded, "maximum_legacy_list": len(largest), "direct_status": direct.status_code})
            initial = counts(storage)
            with frontend_preview(cli.base_url.port, storage) as url:
                subprocess.run(["node", "node_modules/@playwright/test/cli.js", "test",
                    "--config", "playwright.saved-midnight.config.ts", "--project", "history",
                    "--reporter=line", "--output", str(out/"playwright")], cwd=FRONTEND, check=True,
                    env=dict(os.environ, MIDNIGHT_BROWSER_URL=url, MIDNIGHT_EVIDENCE_DIR=str(out),
                             MIDNIGHT_HISTORY_REVIEWED="1" if reviewed else "0"))
            final = counts(storage)
            assert initial == final and final["strategy_midnight_runs"] == 101
            assert all(count == 0 for table, count in final.items() if table != "strategy_midnight_runs")
            write_json(out / "writes.json", {"before_browsing": initial, "after_browsing": final})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reviewed", action="store_true", help="Capture the 50/100 caps on the affected implementation")
    args = parser.parse_args()
    verify(args.data.resolve(), args.out.resolve(), args.reviewed)
