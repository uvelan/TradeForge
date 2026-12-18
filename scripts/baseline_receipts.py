"""Compare a sealed portable backup with a fresh restore before starting the app.

Run python -B -m scripts.baseline_receipts BACKUP RESTORE. Both paths must be
offline. Receipts contain counts and digests only. A match proves parity with
the supplied reference, not that the reference is independently authentic.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from scripts import forex_backup as backup
from scripts.postgres_migrate import digest_rows, source_rows, sqlite_meta
from scripts.t04_cutover_rehearsal import DATABASES, ROOTS, readonly, reconcile


def _hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _store(path):
    # Match the typed, ordered PostgreSQL migration receipts, including row identities.
    counts, hashes = {}, {}
    with readonly(path, immutable=True) as db:
        spec = sqlite_meta(db)
        for name, table in spec["tables"].items():
            counts[name], hashes[name] = digest_rows(source_rows(db, name, table))
    return dict(counts=counts, hashes=hashes, sequences=dict(spec["sequences"]), schema_sha256=_hash(spec))


def _inventory(profile):
    # An immutable SQLite connection ignores sidecars. Refuse them before opening the stores.
    paths = set()
    for entry in profile.rglob("*"):
        name = entry.relative_to(profile).as_posix()
        if entry.is_symlink() or entry.resolve() != entry:
            raise ValueError("Linked profile entry")
        if entry.is_dir():
            continue
        if not entry.is_file():
            raise ValueError("Nonregular profile entry")
        paths.add(name)
    for name in DATABASES:
        if name not in paths or any(name + suffix in paths for suffix in ("-wal", "-shm", "-journal")):
            raise ValueError("Expected two sealed SQLite stores without sidecars")
    files = backup.inspect(profile)
    if backup.MANIFEST in paths:
        paths.remove(backup.MANIFEST)
        manifest = json.loads((profile / backup.MANIFEST).read_bytes())
        if manifest["format"] != backup.FORMAT or manifest["files"] != files:
            raise ValueError("Backup does not match manifest")
    if paths != files.keys():
        raise ValueError("Unexpected file outside portable inventory")
    return files


def receipt(profile: Path) -> dict:
    """Read an offline portable backup or newly restored profile without launching services."""
    if profile.is_symlink():
        raise ValueError("Linked profile")
    profile = profile.resolve(strict=True)
    files = _inventory(profile)
    references = reconcile(profile, immutable=True)
    if references["dangling_receipts"]:
        raise ValueError("Unresolved publication receipts")
    stores = {schema: _store(profile / name) for schema, name in zip(("catalog", "research"), DATABASES)}
    inventory = {}
    for root in ROOTS:
        entries = {path: value for path, value in files.items() if path.startswith(root + "/")}
        inventory[root] = {"count": len(entries), "sha256": _hash(entries)}
    return dict(version=1, stores=stores, inventory=inventory, manifest_sha256=_hash(files),
                references=references["counts"])


def _fresh(path):
    result = subprocess.run(
        [sys.executable, "-B", "-m", "scripts.baseline_receipts", str(path.absolute())],
        cwd=Path(__file__).resolve().parents[1], check=True, capture_output=True,
    )
    return json.loads(result.stdout)


def compare(archive: Path, restored: Path) -> dict:
    """Only a sealed backup can act as the reference for a separate restore."""
    if not (archive / backup.MANIFEST).is_file() or (restored / backup.MANIFEST).exists():
        raise ValueError("Expected a backup and a fresh restore")
    if any((archive / name).samefile(restored / name) for name in DATABASES):
        raise ValueError("Shared store files")
    expected = _fresh(archive)
    if expected != _fresh(restored):
        raise ValueError("Restored evidence differs from backup")
    return dict(matched=True, sha256=_hash(expected), receipt=expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("restore", nargs="?", type=Path)
    args = parser.parse_args()
    try:
        data = compare(args.backup, args.restore) if args.restore else receipt(args.backup)
    except Exception:
        # Database errors and publication checks may contain private file paths or record IDs.
        parser.exit(1, "Offline baseline verification failed. Check the sealed backup and restore.\n")
    print(json.dumps(data, sort_keys=True))


if __name__ == "__main__":
    main()
