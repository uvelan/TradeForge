"""Offline, versioned snapshots of both default TradeForge catalogs. Never overwrite a profile."""

import argparse
import json
import shutil
import sqlite3
from contextlib import closing, nullcontext
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from scripts.t04_cutover_rehearsal import (
    DATABASES,
    digest,
    inventory,
    reconcile,
    snapshot,
)

FORMAT = "TRADEFORGE_FOREX_BACKUP_V1"
MANIFEST = "tradeforge-backup.json"


def independent(source, destination):
    if (
        destination == source
        or destination.is_relative_to(source)
        or source.is_relative_to(destination)
        or destination.exists()
        or destination.is_symlink()
    ):
        raise ValueError("Choose an unused destination outside the source")
    for name in DATABASES:
        path = source / name
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f"Missing or linked database {name}")


def inspect(directory):
    files = inventory(directory)
    for name in DATABASES:
        path = directory / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Missing or linked backup database {name}")
        files[name] = digest(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
            if (
                conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or conn.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise ValueError(f"Invalid backup database {name}")
            if (
                name == DATABASES[1]
                and conn.execute("SELECT 1 FROM sqlite_master WHERE name='recording_archives'").fetchone()
            ):
                for key, checksum in conn.execute("SELECT recording_id,sha256 FROM recording_archives"):
                    if files.get(f"research/tick-archives/{key}.jsonl") != checksum:
                        raise ValueError("Missing or changed recording archive")
    return files


def verify(directory):
    directory = directory.resolve()
    index = directory / MANIFEST
    if index.resolve() != index:
        raise ValueError("Linked manifest")
    manifest = json.loads(index.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        raise ValueError("Invalid backup manifest")
    for path in directory.rglob("*"):
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("Unexpected link in backup")
        if (
            path.is_file()
            and path != index
            and path.relative_to(directory).as_posix() not in manifest["files"]
        ):
            raise ValueError("Unexpected backup file")
    if manifest.get("format") != FORMAT or inspect(directory) != manifest["files"]:
        raise ValueError("Backup inventory mismatch")
    if reconcile(directory)["dangling_receipts"]:
        raise ValueError("Unresolved publication receipts")
    return manifest


def create(source, parent, *, daily: date | None = None, publication_guard=nullcontext):
    source, parent = source.resolve(), parent.resolve()
    name = datetime.now(UTC).strftime("tf-%Y%m%dT%H%M%SZ-") + uuid4().hex[:10]
    if daily is not None:
        name = "tf-daily-" + daily.isoformat()
    target = parent / name
    independent(source, target)
    parent.mkdir(parents=True, exist_ok=True)
    from tradeforge.postgres import active, open_pg
    if active(source / DATABASES[0], "catalog"):
        # PostgreSQL marker files are only a few bytes. Include the size of the
        # original SQLite profiles and current tables when budgeting an export.
        with open_pg("research", "reader") as pg:
            database_bytes = pg.execute("""SELECT coalesce(sum(pg_total_relation_size(oid)),0)
                FROM pg_class WHERE relkind='r' AND relnamespace IN
                ('research'::regnamespace, 'catalog'::regnamespace)""").fetchone()[0]
        database_bytes = max(int(database_bytes), sum(
            max((p.stat().st_size for p in (source/name).parent.glob(Path(name).name + ".pre-postgres-*")),
                default=0) for name in DATABASES))
    else:
        database_bytes = sum((source / name).stat().st_size for name in DATABASES)
    required = database_bytes + sum(inventory(source, sizes_only=True).values())
    if shutil.disk_usage(parent).free < required + 16 * 1024 * 1024:
        raise ValueError("Insufficient free space for backup")
    with TemporaryDirectory(dir=parent, prefix="pending-") as work:
        stage = Path(work) / "snapshot"
        snapshot(source, stage)
        for name in DATABASES:
            with closing(sqlite3.connect(stage / name)) as conn:
                if conn.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
                    raise ValueError("Cannot seal database")
        manifest = {"format": FORMAT, "created_at": datetime.now(UTC).isoformat(), "files": inspect(stage)}
        (stage / MANIFEST).write_text(json.dumps(manifest, sort_keys=True, indent=2), encoding="utf-8")
        verify(stage)
        with publication_guard():
            stage.rename(target)
    return target


def restore(directory, target):
    if target.is_symlink() or target.exists():
        raise ValueError("Restore requires an unused destination")
    directory, target = directory.resolve(), target.resolve()
    independent(directory, target)
    manifest = verify(directory)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent, prefix="restoring-") as work:
        stage = Path(work) / "profile"
        # Derive paths from a fresh inventory, never from user-controlled manifest keys.
        for name in [*DATABASES, *inventory(directory)]:
            out = stage / name
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(directory / name, out)
        if inspect(stage) != manifest["files"] or reconcile(stage)["dangling_receipts"]:
            raise ValueError("Restored profile failed verification")
        if target.exists() or target.is_symlink():
            raise ValueError("Restore destination changed")
        stage.rename(target)
    return target


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    for name in ("create", "verify", "restore"):
        sub = commands.add_parser(name)
        sub.add_argument("source", type=Path)
        if name != "verify":
            sub.add_argument("destination", type=Path)
    args = cli.parse_args()
    if args.action == "verify":
        print("Verified", len(verify(args.source)["files"]), "files")
    elif args.action == "restore":
        print(restore(args.source, args.destination))
    else:
        print(create(args.source, args.destination))


if __name__ == "__main__":
    main()
