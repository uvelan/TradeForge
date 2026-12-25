"""Shared helpers for scripts/verify_t10_*.py verification harnesses."""
from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Any


def digest(value: Any) -> str:
    """Return the canonical SHA-256 hex digest of a JSON-serializable value."""
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return sha256(payload).hexdigest()


def write_json(path: Path, value: Any) -> None:
    """Create parent directories and write pretty-printed UTF-8 JSON with trailing newline."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, default=str) + "\n", encoding="utf-8")


@contextmanager
def private_case(directory: Path, db: Any, storage: Any, *, initialize: bool = False) -> Iterator[None]:
    """Temporarily isolate db.DATABASE and storage.MARKET_DIR into directory."""
    original = db.DATABASE, storage.MARKET_DIR
    directory.mkdir()
    db.DATABASE = directory / "tradeforge.sqlite3"
    storage.MARKET_DIR = directory / "market"
    try:
        if initialize:
            db.initialize()
        yield
    finally:
        db.DATABASE, storage.MARKET_DIR = original
