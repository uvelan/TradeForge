"""Read-only adapters and disposable compatibility rehearsal for the two FX comparison formats."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from ..receipts._checks import check, document
from ._reader import Archive, Book, Identity, digest, read

__all__ = ["Archive", "Book", "Identity", "Proof", "read", "rehearse", "verify_drain"]


@dataclass(frozen=True)
class Proof:
    books: tuple[Book, ...]
    digest: str
    stages: tuple[str, ...]


def verify_drain(before: Archive, after: Archive) -> None:
    """Observe a supplied protection-only drain. Never synthesize exits or edit old histories."""
    check(before.status == "DRAINING" and after.drained, "drain has not completed")
    check(tuple(b.identity for b in before.books) == tuple(b.identity for b in after.books), "changed origin")
    previous, current = document(before.original), document(after.original)
    check(previous["started_ms"] == current["started_ms"] and previous["updated_ms"] <= current["updated_ms"]
          and digest(previous["config"]) == digest(current["config"])
          and before.review_digest == after.review_digest, "changed drain inputs")
    for arm, book in previous["books"].items():
        new = current["books"][arm]
        for old_rows, rows in ((book["actions"], new["actions"]), (book["events"], new["events"]),
                               (book["state"]["episodes"], new["state"]["episodes"])):
            check(digest(old_rows) == digest(rows[:len(old_rows)]), "history changed during drain")
        for row in new["actions"][len(book["actions"]):]:
            check(row["at"] >= previous["updated_ms"] and (row["action"] in ("UNPRICE", "CANCEL", "EXPIRE")
                  or (row["action"] == "FILL" and row["data"]["action"] == "EXIT")), "risk added during drain")


def _native(path: Path, archive: Archive) -> None:
    # These reader functions only consume the supplied copy. Never call start(), tick() or publish().
    from scripts import ai_comparison

    session = ai_comparison._checkpoint(path)
    check(digest(session) == digest(document(archive.original)), "native history differs")
    if archive.version == 3:
        from scripts import overnight_runtime

        # Verify every native ledger transition without invoking a trained reviewer.
        overnight_runtime.reconcile(session, protection=True)
    rows = ai_comparison.report(session)["rows"]
    for row, book in zip(rows, archive.books, strict=True):
        arm = book.identity.legacy_id
        ledger = session["books"][arm]["state"]
        check((row["arm"], row["attempts"], row["fills"], row["closed"], row["pending"], row["open"],
               row["net_cents"], ledger["cash"], digest(ledger), digest(session["books"][arm]))
              == (arm, book.attempts, book.fills, book.closed, book.pending, book.opened, book.net_cents,
                  book.cash_cents, book.ledger_digest, book.history_digest), "native book parity failed")
    check(sha256(path.read_bytes()).hexdigest() == archive.source_digest, "reader changed source")


def _copy(destination: Path, archives: dict[str, Archive], names: bytes | None, source: Path | None = None) -> None:
    destination.mkdir()
    for family, archive in archives.items():
        data = archive.original if source is None else (source / family / "book.json").read_bytes()
        check(sha256(data).hexdigest() == archive.source_digest, "mixed or changed checkpoint")
        folder = destination / family
        folder.mkdir()
        path = folder / "book.json"
        with path.open("xb") as stream:
            stream.write(data)
        restored = read(family, path.read_bytes(), names)
        check(archive == restored, "restore parity failed")
        _native(path, restored)


def rehearse(raw: dict[str, bytes], directory: Path, *, draining: dict[str, bytes] | None = None) -> Proof:
    """Use authenticated stopped sources and an unused disposable directory. No in-place writes.

    When provided, draining contains the two actual earlier checkpoints. Otherwise the
    rehearsal verifies the already-drained boundary, with no claim about earlier transitions.
    """
    families = ("Original", "V3")
    names = raw.get("strategy-names.csv")
    snapshots = {family: read(family, raw[family], names) for family in families}
    check(all(s.drained for s in snapshots.values()), "both sessions must be drained")
    directory.mkdir()
    stages = []
    if draining is not None:
        active = {family: read(family, draining[family], names) for family in families}
        for family in families:
            verify_drain(active[family], snapshots[family])
        _copy(directory / "draining", active, names)
        stages.append("draining")
    # Rollback selects the verified native backup, never the candidate export or an older active ledger.
    for stage, source in (("backup", None), ("export", "backup"), ("restore", "export"), ("rollback", "backup")):
        _copy(directory / stage, snapshots, names, directory / source if source else None)
        stages.append(stage)
    pins = {family: s.source_digest for family, s in snapshots.items()}
    if names is not None:
        pins["names"] = sha256(names).hexdigest()
    books = tuple(b for archive in snapshots.values() for b in archive.books)
    return Proof(books, digest(pins), tuple(stages))
