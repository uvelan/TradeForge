"""Frozen inputs are bytes supplied by the operator, never a live ledger handle."""
from hashlib import sha256
from pathlib import Path

SOURCES = ("Original", "V3", "launch.json", "deadline.json", "reconciliation.csv", "protection/verified-exits.csv")
PROJECTIONS = ("agents.csv", "parents.csv", "reservations.csv", "decisions.csv")
DOCUMENTS = ("manifest.json", "strategy-names.csv")


def snapshot(directory: Path, *, manifest_digest: str, names_digest: str) -> dict[str, bytes]:
    """Read a flat, private snapshot with pinned manifest and naming registry."""
    if directory.is_symlink() or directory.is_junction():
        raise ValueError("snapshot must be an independent directory")
    root = directory.resolve(strict=True)
    files = {name: root / name.replace("/", "_") for name in (*DOCUMENTS, *SOURCES, *PROJECTIONS)}
    if set(root.iterdir()) != set(files.values()):
        raise ValueError("snapshot file inventory mismatch")

    def read(path: Path) -> bytes:
        if path.is_symlink() or path.is_junction() or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("snapshot contains a linked or invalid file")
        return path.read_bytes()

    raw = {}
    for name, path in files.items():
        raw[name] = read(path)
        if name in DOCUMENTS:
            expected = manifest_digest if name == DOCUMENTS[0] else names_digest
            if sha256(raw[name]).hexdigest() != expected.lower():
                raise ValueError(f"untrusted {name}")
    if any(read(path) != raw[name] for name, path in files.items()):
        raise ValueError("snapshot changed during read")
    return raw
