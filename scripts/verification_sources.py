"""Validate the pinned Windows verification inputs without modifying any provider files."""
from contextlib import closing
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import sqlite3
import tempfile

if __package__:
    from . import t10_numerical_acceptance as t10
else:
    import t10_numerical_acceptance as t10


SOURCES = {
    "backend": "TRADEFORGE_T10_SOURCE_STORAGE",
    "paired": "TRADEFORGE_COMPARISON_SOURCE_DIR",
    "midnight": "TRADEFORGE_MIDNIGHT_QUOTES",
}
MIDNIGHT_PIN = t10.ROOT / "docs/midnight-fvg/manifest.json"


def source_root(job):
    key = SOURCES[job]
    value = os.environ.get(key)
    if not value or not Path(value).is_dir():
        raise ValueError(f"Missing approved read-only source {key}")
    return Path(value).resolve(strict=True)


def digest(root, path, expected=None):
    if not path.is_file() or path.resolve(strict=True) != path or not path.is_relative_to(root):
        raise ValueError(f"Missing or linked verification input: {path.name}")
    with path.open("rb") as source:
        value = file_digest(source, "sha256").hexdigest()
    if expected is not None and value != expected:
        raise ValueError(f"SHA-256 mismatch: {path.name}")
    return value


def snapshot_inventory(job):
    """Private-only whole-snapshot fingerprint, including sidecars and metadata."""
    root = source_root(job)
    records = []
    for path in root.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise ValueError("Linked entry in the staged snapshot")
        if path.is_dir():
            continue
        before = path.stat()
        if not path.is_file() or (os.name == "nt" and not before.st_file_attributes & 1):
            raise ValueError(f"Expected a read-only staged file for {SOURCES[job]}")
        checksum = digest(root, path)
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError("Snapshot changed while hashing")
        records.append((path.relative_to(root).as_posix(), after.st_size, after.st_mtime_ns, checksum))
    return dict(files=len(records), sha256=sha256(json.dumps(sorted(records)).encode()).hexdigest())


def midnight_files(root):
    # Use the repository's pins, never hashes supplied solely by the staged data.
    pin = json.loads(MIDNIGHT_PIN.read_bytes())
    manifest = root / "manifest.json"
    hashes = {"manifest.json": digest(root, manifest)}
    if json.loads(manifest.read_bytes()) != pin:
        raise ValueError("Midnight manifest differs from the approved archive")
    expected = {part["file"]: part["sha256"] for part in pin["partitions"]}
    if not expected or len(expected) != len(pin["partitions"]):
        raise ValueError("Invalid Midnight partition list")
    actual = {p.name for p in root.iterdir() if p.suffix.lower() == ".parquet"}
    if actual != set(expected):
        raise ValueError(f"Midnight partition set changed: expected {len(expected)}, found {len(actual)}")
    for name, checksum in expected.items():
        hashes[name] = digest(root, root / name, checksum)
    return hashes


def archive_files(root, include_csv):
    archive = root / "research" if include_csv else root
    catalog = archive / "tradeforge.sqlite3"
    files = {catalog: digest(root, catalog)}
    for ext in ("-wal", "-shm"):
        sidecar = catalog.with_name(catalog.name + ext)
        if sidecar.exists():
            if ext == "-wal" and sidecar.stat().st_size:
                raise ValueError("Stage a consistent checkpointed catalog before verification")
            files[sidecar] = digest(root, sidecar)
    pins = json.loads(t10.ARCHIVE_PIN.read_bytes())["run"]["selection"]["series"]
    csv = json.loads(t10.CSV_PIN.read_bytes()) if include_csv else None
    with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Staged catalog integrity failure")
        for symbol in t10.SYMBOLS:
            series, = (s for s in pins.values() if s["symbol"] == symbol and s["timeframe"] == "M5")
            part, = series["partitions"]
            row = db.execute("SELECT relative_path FROM datasets WHERE id=? AND sha256=?",
                             (part["id"], part["sha256"])).fetchone()
            if not row or not isinstance(row[0], str):
                raise ValueError(f"Missing catalog pin for {symbol}")
            market = archive / "market"
            path = market / row[0]
            if not path.is_relative_to(market):
                raise ValueError("Invalid partition location")
            files[path] = digest(root, path, part["sha256"])
            if csv is not None:
                path = root / "tf-i08e-source" / f"{symbol}_{t10.DAY}_M5_BID.csv"
                files[path] = digest(root, path, csv[symbol]["provider_m5_sha256"])
    return {path.relative_to(root).as_posix(): value for path, value in files.items()}


def inspect_source(job, previous=None):
    key = SOURCES[job]
    phase = "Source changed or unavailable after preflight" if previous else "Source preflight failed"
    try:
        root = source_root(job)
        hashes = midnight_files(root) if job == "midnight" else archive_files(root, job == "backend")
        fingerprint = sha256(json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        receipt = {"files": len(hashes), "sha256": fingerprint,
                   "location_sha256": sha256(os.fsencode(root)).hexdigest()}
        if previous is not None and receipt != previous:
            raise ValueError("Staged file identity differs from preflight")
        return receipt
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        raise ValueError(f"{phase} for {key}: {exc}") from exc


def preflight(jobs, evidence=None):
    roots = {job: source_root(job) for job in jobs if job in SOURCES}
    for job, root in roots.items():
        if os.name == "nt" and root.is_relative_to(Path(tempfile.gettempdir()).resolve()):
            raise ValueError(f"Move {SOURCES[job]} outside the Windows temporary directory")
        if evidence is not None and evidence.resolve().is_relative_to(root):
            raise ValueError("Keep writable evidence outside verification inputs")
        if any(root.is_relative_to(other) for name, other in roots.items() if name != job):
            raise ValueError("Stage independent T10, paired and Midnight source directories")
    return {job: inspect_source(job) for job in roots}


if __name__ == "__main__":
    try:
        print(json.dumps(preflight(SOURCES), indent=2))
    except (OSError, ValueError) as error:
        print(f"BLOCKED {error}")
        raise SystemExit(2) from error
