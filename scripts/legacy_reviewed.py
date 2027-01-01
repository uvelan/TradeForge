"""Additional paired private import parity. Emits only aggregate results, never source material."""

import asyncio
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import httpx

from scripts import verification_sources as sources
from scripts.legacy_compare import CONTROL, native_reference, require_match
from scripts.legacy_fixtures import fingerprint
from scripts.verify_independence import isolated_cli

OPERATION = "/research POST /research/api/market/import/reviewed"


def _files(root):
    catalog = root / "tradeforge.sqlite3"
    pinned = json.loads(sources.t10.ARCHIVE_PIN.read_bytes())["run"]["selection"]["series"]
    result = {}
    with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for symbol in sources.t10.SYMBOLS:
            (entry,) = (e for e in pinned.values() if e["symbol"] == symbol and e["timeframe"] == "M5")
            (part,) = entry["partitions"]
            (relative,) = db.execute(
                "SELECT relative_path FROM datasets WHERE id=? AND sha256=?", (part["id"], part["sha256"])
            ).fetchone()
            file = (root / "market" / relative).resolve(strict=True)
            if not file.is_relative_to(root / "market") or file.stat().st_size > 1048576:
                raise ValueError("Expected an approved market partition")
            raw = file.read_bytes()
            if sha256(raw).hexdigest() != part["sha256"]:
                raise ValueError("Partition changed")
            result[symbol] = raw
    return result


async def _exercise(files):
    from research_backend.app import db, main, storage
    from tradeforge import api

    root = Path(os.environ["TRADEFORGE_STORAGE"]).resolve(strict=True)
    if db.DATABASE.exists() or any(not p.resolve().is_relative_to(root) for p in (db.DATABASE, storage.MARKET_DIR)):
        raise RuntimeError("Requires disposable local storage")
    with closing(sqlite3.connect(db.DATABASE)) as conn:
        conn.row_factory = sqlite3.Row
        db.initialize_sqlite(conn)
        conn.commit()
    if not all(Path(mod.__file__).resolve().is_relative_to(Path.cwd()) for mod in (main, api)):
        raise ValueError("Unexpected import")
    receipts = {}
    transport = httpx.ASGITransport(app=api.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1", trust_env=False) as client:
        for name, raw in files.items():
            with patch.object(storage, "utc_now", return_value="2026-12-31T00:00:00.000Z"):
                response = await client.post(OPERATION.split()[2], files={"file": ("reviewed.parquet", raw)})
            if response.status_code != 200:
                raise ValueError("Import unavailable")
            data = response.json()
            (part,) = data["partitions"]
            if data["source_sha256"] != sha256(raw).hexdigest() or part["sha256"] != data["source_sha256"]:
                raise ValueError("Import identity changed")
            receipts[OPERATION + " " + name] = fingerprint(response)
    return {"control_commit": CONTROL, "fixtures": receipts, "allowed": [OPERATION]}


@contextmanager
def _unchanged():
    if not __debug__ or os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
        raise PermissionError("Offline private verification only")
    before = sources.preflight(("paired",))["paired"]
    inventory = sources.snapshot_inventory("paired")
    try:
        yield
    finally:
        sources.inspect_source("paired", before)
        if inventory != sources.snapshot_inventory("paired"):
            raise ValueError("Approved source changed")


def collect():
    with _unchanged():
        files = _files(sources.source_root("paired"))
        with patch.dict(os.environ), isolated_cli(), asyncio.Runner() as loop:
            loop.get_loop()
            with (
                patch("socket.socket.connect", side_effect=AssertionError("No external calls")),
                patch("socket.getaddrinfo", side_effect=AssertionError("No DNS")),
                patch("socket.socket.bind", side_effect=AssertionError("No listeners")),
                patch("subprocess.Popen", side_effect=AssertionError("No children")),
            ):
                return loop.run(_exercise(files))


def main():
    if not __debug__ or os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
        raise SystemExit("Private fixtures require local execution with assertions")
    try:
        with _unchanged():
            original = native_reference(reviewed=True)
            actual = collect()
        require_match(original, actual)
        if len(actual["fixtures"]) != 2:
            raise ValueError("Incomplete coverage")
    except Exception as exc:
        raise SystemExit("Reviewed import parity failed (" + type(exc).__name__ + ")") from None
    print(
        json.dumps(
            {
                "control_commit": CONTROL,
                "matches": 2,
                "unchanged_sources": True,
                "receipt_sha256": sha256(json.dumps(actual, sort_keys=True).encode()).hexdigest(),
            }
        )
    )


if __name__ == "__main__":
    main()
