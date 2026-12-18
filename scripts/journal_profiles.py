"""Optional private Journal coverage for IDs in an offline, portable restore."""
import json
import os
from pathlib import Path
import re

from scripts.forex_backup import DATABASES, FORMAT, MANIFEST
from scripts.t04_cutover_rehearsal import digest, readonly


def _plain(path):
    if path.is_symlink() or path.is_junction() or path.resolve(strict=True) != path:
        raise ValueError("Linked profile path")
    if path.is_file() and path.stat().st_nlink != 1:
        raise ValueError("Shared profile file")
    return path


def _check_stores(profile, files):
    if (profile / MANIFEST).exists() or (profile / ".terminal-control").exists():
        raise ValueError("Choose an unused restore, not a backup or terminal profile")
    for name in DATABASES:
        path = _plain(profile / name)
        if not path.is_file() or any(Path(str(path) + suffix).exists()
                                     for suffix in ("-wal", "-shm", "-journal")):
            raise ValueError("Expected closed SQLite stores")
        with path.open("rb") as stream:
            header = stream.read(20)
        if header[:16] != b"SQLite format 3\0" or header[18:] != b"\x01\x01":
            raise ValueError("Expected sealed portable SQLite files")
        if digest(path) != files[name]:
            raise ValueError("Database does not match the reference manifest")


def _versions(db):
    for kind, query in (
        ("strategy", "SELECT version_id,version,'FX' FROM strategy_versions"),
        ("cash", "SELECT id,revision,venue FROM cash_rule"),
        ("daily", "SELECT id,revision,venue FROM daily_research WHERE kind='RULE'"),
    ):
        pattern = r"SV-[0-9a-f]{32}" if kind == "strategy" else r"[0-9a-f]{64}"
        for key, revision, venue in db.execute(query):
            if (not isinstance(key, str) or not re.fullmatch(pattern, key)
                    or not isinstance(revision, int) or revision < 1
                    or venue not in ("NSE", "BSE", "FX")):
                raise ValueError("Invalid saved version metadata")
            yield dict(id=f"saved.{kind}.{key}", label=f"Saved {kind} version {revision}",
                       source="scripts/journal_profiles.py", version=revision, market=venue,
                       settings={"offline": True})


def saved_versions(profile, manifest):
    """Read the three allowed ID columns and their version/venue metadata only."""
    profile = _plain(profile.absolute())
    manifest = _plain(manifest.absolute())
    active = [Path(__file__).resolve().parents[1] / "storage"]
    active.extend(Path(os.environ[k]) for k in ("TRADEFORGE_STORAGE", "TRADEFORGE_DATA_DIR")
                  if os.environ.get(k))
    for root in active:
        root = root.resolve()
        if profile.is_relative_to(root) or root.is_relative_to(profile):
            raise ValueError("Active profile excluded")
    if (manifest.name != MANIFEST or not manifest.is_file()
            or manifest.is_relative_to(profile) or profile.is_relative_to(manifest.parent)):
        raise ValueError("Supply a separate portable backup manifest")
    reference = json.loads(manifest.read_bytes())
    if reference["format"] != FORMAT:
        raise ValueError("Invalid portable backup format")
    _check_stores(profile, reference["files"])
    with readonly(profile / DATABASES[1], immutable=True) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        rows = list(_versions(db))
    _check_stores(profile, reference["files"])
    return sorted(rows, key=lambda row: row["id"])
