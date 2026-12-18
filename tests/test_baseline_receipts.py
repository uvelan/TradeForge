"""Use synthetic profiles and verify that independent readers only emit aggregates."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from research_backend.app import db
from scripts import baseline_receipts as checks
from scripts import forex_backup as backup
from tradeforge.database import open_database


@pytest.fixture
def pair(tmp_path):
    profile = tmp_path / "source"
    open_database(profile).dispose()
    research = profile / "research"
    research.mkdir(exist_ok=True)
    with closing(sqlite3.connect(profile / backup.DATABASES[1])) as conn, conn:
        conn.row_factory = sqlite3.Row
        db.initialize_sqlite(conn)
        conn.execute("INSERT INTO journal_entries VALUES ('R-1','R',1,'private-title','private-text','2026-01-01')")
    (research / "journal").mkdir()
    (research / "journal/private-log.md").write_text("private-text", encoding="utf-8")
    (research / "market").mkdir()
    (research / "market/private-history.parquet").write_bytes(b"fixture")
    archive = backup.create(profile, tmp_path / "snapshots")
    restored = backup.restore(archive, tmp_path / "restored")
    return archive, restored


def run(*paths):
    return subprocess.run(
        [sys.executable, "-B", "-m", "scripts.baseline_receipts", *map(str, paths)],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
    )


def test_repeatable_private_receipt(pair):
    archive, restored = pair
    before = backup.inspect(restored)
    result = run(*pair)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["matched"] and len(data["sha256"]) == 64
    assert "private-" not in result.stdout and str(archive) not in result.stdout
    receipt = data["receipt"]
    assert receipt == checks.receipt(restored) == checks.receipt(archive)
    assert receipt["inventory"]["research/journal"]["count"] == 1
    assert receipt["inventory"]["research/market"]["count"] == 1
    assert receipt["stores"]["research"]["counts"]["journal_entries"] == 1
    assert "dataset_versions" in receipt["stores"]["catalog"]["counts"]
    assert "strategy_decisions" in receipt["stores"]["research"]["hashes"]
    assert "desk_forward" in receipt["stores"]["research"]["hashes"]
    assert backup.inspect(restored) == before


def test_detects_equal_count_replacement(pair):
    archive, restored = pair
    with closing(sqlite3.connect(restored / backup.DATABASES[1])) as conn, conn:
        conn.execute("INSERT INTO desk_policy VALUES ('test','{}')")
    first = checks.receipt(restored)["stores"]["research"]
    with closing(sqlite3.connect(restored / backup.DATABASES[1])) as conn, conn:
        conn.execute("UPDATE desk_policy SET payload='[]' WHERE key='test'")
    second = checks.receipt(restored)["stores"]["research"]
    assert first["counts"] == second["counts"]
    assert first["hashes"]["desk_policy"] != second["hashes"]["desk_policy"]
    with pytest.raises(ValueError, match="differs"):
        checks.compare(archive, restored)


def test_changed_journal_fails_closed_and_redacts_paths(pair):
    archive, restored = pair
    (restored / "research/journal/private-log.md").write_text("changed", encoding="utf-8")
    result = run(*pair)
    assert result.returncode != 0 and not result.stdout
    assert "verification failed" in result.stderr
    assert "private-" not in result.stderr and str(archive) not in result.stderr
    (archive / "research/market/private-history.parquet").unlink()
    with pytest.raises(ValueError, match="manifest"):
        checks.receipt(archive)


def test_rejects_active_or_non_independent_profiles(pair):
    archive, restored = pair
    with pytest.raises(ValueError, match="fresh restore"):
        checks.compare(archive, archive)
    (restored / (backup.DATABASES[1] + "-wal")).write_bytes(b"uncommitted")
    with pytest.raises(ValueError, match="sidecars"):
        checks.receipt(restored)
