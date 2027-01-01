"""Local, one-shot rehearsal for a fenced tf_evidence copy.

The verifier must retain its pin independently of the image and tail. Neither
a local file nor a digest proves off-host freshness or revocation. This path
cannot transfer a backup lease, authorise a writer or release a restored copy.
"""

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from psycopg.pq import TransactionStatus

from . import storage_profiles as store


def split(image, position: int):
    """Freeze an exact prefix and ordered suffix across all three tables."""
    store.validate_snapshot(image, image["market"])
    if type(position) is not int or not 0 <= position <= image["position"]:
        raise ValueError("Invalid frozen position")
    suffix = {r["delivery"] for r in image["tables"]["observation"] if r["position"] > position}
    base, tail = {}, {}
    for name, rows in image["tables"].items():
        base[name] = [row for row in rows if row["delivery"] not in suffix]
        tail[name] = [row for row in rows if row["delivery"] in suffix]
    return dict(image, tables=base, position=position), tail


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _directory(root: Path, profile: store.Profile):
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("Expected a separate canonical witness directory")
    store.disjoint(root, profile.data, profile.backup)


def _sync_directory(root: Path):
    if os.name == "posix":
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


@dataclass(frozen=True)
class Pin:
    source: store.Profile
    directory: Path
    digest: str

    @property
    def path(self) -> Path:
        return self.directory / (self.source.market + ".json")

    def _read(self):
        _directory(self.directory, self.source)
        if self.path.resolve(strict=True) != self.path or not self.path.is_file() or self.path.stat().st_nlink != 1:
            raise PermissionError("Unverified witness location")
        raw = self.path.read_bytes()
        if _digest(raw) != self.digest:
            raise PermissionError("Missing or changed independent receipt")
        record = json.loads(raw)
        if (
            record["format"] != "tf_evidence.recovery.v1"
            or record["cluster"] != self.source.cluster
            or record["market"] != self.source.market
            or record["profile"] != str(self.source.profile)
        ):
            raise PermissionError("Wrong witness scope")
        return record

    def authority(self, market, profile):
        if (market, profile) != (self.source.market, self.source.profile):
            raise PermissionError("Different recovery scope")
        data = self._read()
        mark = store.Checkpoint(
            market,
            profile,
            data["generation"],
            data["position"],
            data["rights"],
            data["stop_revision"],
            data["receipt_digest"],
        )
        return store.RecoveryOrder(mark, frozenset(UUID(item) for item in data["removed"]), data["retention_revision"])

    def verify(self, base: bytes, tail: bytes):
        record = self._read()
        if _digest(base) != record["base_digest"] or _digest(tail) != record["tail_digest"]:
            raise ValueError("Unwitnessed image or tail")
        return json.loads(base), json.loads(tail)


def capture(
    conn,
    source: store.Profile,
    directory: Path,
    *,
    position: int,
    stop_revision: int,
    retention_revision: int,
    removed: frozenset[UUID],
) -> Pin:
    """Read a committed, fenced source directly. Never accept a backup as the witness.

    The caller supplies the independent stop and removal controls. A directory
    records a single frozen boundary per market and cannot be silently renewed.
    """
    _directory(directory, source)
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise PermissionError("Require a fresh recovery observer")
    with conn.transaction():
        store.check_instance(conn, source)
        owner = conn.execute(
            "SELECT generation,position,rights FROM tf_evidence.owner "
            "WHERE profile=%s AND market=%s AND mode='quarantined' AND NOT restored "
            "AND writer_pid IS NULL AND writer_start IS NULL FOR SHARE",
            (source.profile, source.market),
        ).fetchone()
        if owner is None:
            raise PermissionError("Source is not fenced")
        generation, end, rights = owner
        image = store.export_rows(conn, source)
        if image["position"] != end:
            raise ValueError("Owner and receipt disagree")
        base, tail = split(image, position)
        mark = store.Checkpoint(
            source.market, source.profile, generation, end, rights, stop_revision, store.receipt_digest(image)
        )
        order = store.RecoveryOrder(mark, removed, retention_revision)
        store.reconcile_copy(base, tail, order)
        record = {
            "format": "tf_evidence.recovery.v1",
            "market": source.market,
            "profile": str(source.profile),
            "cluster": source.cluster,
            "generation": generation,
            "position": end,
            "rights": rights,
            "stop_revision": stop_revision,
            "retention_revision": retention_revision,
            "removed": sorted(map(str, removed)),
            "receipt_digest": mark.receipt_digest,
            "base_position": position,
            "base_digest": store.receipt_digest(base),
            "tail_digest": store.receipt_digest(tail),
        }
        raw = store.canonical(record).encode()
        pin = Pin(source, directory, _digest(raw))
        with pin.path.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        _sync_directory(directory)
        _sync_directory(directory.parent)
        if pin.authority(source.market, source.profile) != order:
            raise PermissionError("Unverified recovery witness")
    return pin


def restore(conn, target: store.Profile, pin: Pin, base: bytes, tail: bytes):
    """Verify a lost-source rehearsal. Directory absence alone never grants ownership."""
    source = pin.source
    if source.cluster == target.cluster or (target.market, target.profile) != (source.market, source.profile):
        raise PermissionError("Require a distinct replacement in the same scope")
    store.disjoint(source.data, source.backup, target.data, target.backup, pin.directory)
    frozen, suffix = pin.verify(base, tail)

    def current(market, profile):
        if source.data.exists() or source.data.is_symlink():
            raise PermissionError("Original source still present")
        return pin.authority(market, profile)

    return store.restore_fenced(conn, target, frozen, suffix, current)
