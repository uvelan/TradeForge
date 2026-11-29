"""Fault injection for the disposable native-replay browser fixture."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

from research_backend.app import db


def counts():
    tables = ("journal_entries", "chart_snapshots", "trades", "trade_events", "plan_paper_events", "imported_fills")
    return {table: db.one(f"SELECT COUNT(*) AS n FROM {table}")["n"] for table in tables}


def seed():
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        assert conn.execute("SELECT count(*) FROM journal_entries").fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM chart_snapshots").fetchone()[0] == 2
        conn.executemany("INSERT INTO journal_entries VALUES (?,?,?,?,?,?)", [
            (f"Q-{i:05d}", "Q", i, f"Controlled topic {i}", "Question without a recorded decision.",
             "2099-01-01T00:00:00+00:00") for i in range(1, 500)
        ])
        # This tag is free text. A Question with it is still just a Question.
        conn.execute("INSERT INTO journal_entry_context VALUES (?,?)",
                     ("Q-00499", json.dumps({"tags": ["no-trade"]})))
    return counts()


def corrupt(capture_id):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        assert conn.execute("SELECT count(*) FROM chart_snapshots").fetchone()[0] == 2
        data=json.loads(conn.execute("SELECT metadata FROM chart_snapshots WHERE id=?",(capture_id,)).fetchone()[0])
        ref=data["decision_replay"]
        assert ref["view"] == "comparison"
        old=ref["time"]
        lane=next(lane for lane in data["lanes"] if lane["role"]=="comparison")
        ref["time"]=next(t for t in lane["bar_times"] if t<old)
        # Simulate damaged storage below the immutable writer. Restore the same guard before commit.
        guard = conn.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='protect_chart_snapshots_update'").fetchone()[0]
        conn.execute("DROP TRIGGER protect_chart_snapshots_update")
        conn.execute("UPDATE chart_snapshots SET metadata=? WHERE id=?",
                     (json.dumps(data,sort_keys=True,separators=(",",":")),capture_id))
        conn.execute(guard)
    return {"from": old, "to": ref["time"], "id":capture_id}


if __name__ == "__main__":
    root=Path(os.environ["TRADEFORGE_STORAGE"]).resolve()
    if not root.name.startswith("native-replay-") or Path(os.environ["TRADEFORGE_DATA_DIR"]).resolve()!=root/"research":
        raise SystemExit("Requires the native-replay harness's disposable research directory")
    match sys.argv[1:]:
        case ["seed"]: result=seed()
        case ["counts"]: result=counts()
        case ["corrupt", capture]: result=corrupt(capture)
        case _: raise SystemExit("Expected seed, counts, or corrupt CAPTURE")
    print(json.dumps(result))
