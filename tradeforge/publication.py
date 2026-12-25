"""One partition registry for fixed and research publications.

Callers hold the owner's write transaction through publish() and its dependent
metadata writes. The file is immutable and complete before any row can commit.

Lock order (mandatory to prevent deadlocks):
    1. database/trading.sqlite3 (PostgreSQL advisory lock 8347602)
    2. research/tradeforge.sqlite3 (PostgreSQL advisory lock 8347601)
"""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
from tempfile import TemporaryFile
import threading
from time import sleep

import pyarrow.parquet as pq

from .catalog import CatalogIntegrityError, verify_artifact

CATALOG_WRITER = 8347602
_LOCK_STATE = threading.local()


def _held_owners():
    owners = getattr(_LOCK_STATE, "owners", None)
    if owners is None:
        owners = {}
        _LOCK_STATE.owners = owners
    return owners


def assert_catalog_lock_order(database):
    """Fail immediately if the caller already holds tradeforge.sqlite3 on this thread."""
    key = Path(database).resolve()
    if _held_owners().get(key, 0) > 0:
        raise RuntimeError(
            "Lock order violation: database/trading.sqlite3 must be locked before research/tradeforge.sqlite3"
        )


class _CatalogRegistry:
    """Write both the receipt and dataset in the same PostgreSQL transaction."""
    def __init__(self, connection):
        self.connection = connection

    @property
    def in_transaction(self):
        return self.connection.in_transaction()

    def execute(self, query, args):
        from .pg_research import bind
        query = query.replace("partition_publications_v1", "research.partition_publications_v1")
        return self.connection.exec_driver_sql(*bind(query, args))


@contextmanager
def catalog_transaction(database, connection):
    """Acquire the publication owner transaction after the catalog write lock.

    Enforces lock order: trading.sqlite3 (8347602) -> tradeforge.sqlite3 (8347601).
    """
    from .postgres import active
    if not connection.in_transaction():
        raise RuntimeError("Catalog write transaction must be held before opening tradeforge.sqlite3")
    postgres = connection.dialect.name == "postgresql"
    if postgres != active(database, "research"):
        raise CatalogIntegrityError("Catalog and research storage profiles do not match")
    if postgres:
        from .pg_research import WRITER
        already_research = bool(connection.exec_driver_sql(
            "SELECT 1 FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory' "
            "AND classid=0 AND objid=%s AND objsubid=1 AND granted",
            (WRITER,),
        ).fetchone())
        already_catalog = bool(connection.exec_driver_sql(
            "SELECT 1 FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory' "
            "AND classid=0 AND objid=%s AND objsubid=1 AND granted",
            (CATALOG_WRITER,),
        ).fetchone())
        if already_research and not already_catalog:
            raise RuntimeError(
                "Lock order violation: catalog lock (8347602) must be acquired before research lock (8347601)"
            )
        connection.exec_driver_sql(f"SELECT pg_advisory_xact_lock({CATALOG_WRITER})")
        connection.exec_driver_sql(f"SELECT pg_advisory_xact_lock({WRITER})")
        yield _CatalogRegistry(connection)
    else:
        assert_catalog_lock_order(database)
        with owner_transaction(database) as db:
            yield db


@contextmanager
def owner_transaction(database):
    """Keep the independent SQLite commit boundary for portable profiles.

    When combining with database/trading.sqlite3, callers MUST lock
    trading.sqlite3 first and enter owner_transaction() second.
    """
    database = Path(database)
    database.parent.mkdir(parents=True, exist_ok=True)
    key = database.resolve()
    owners = _held_owners()
    with closing(sqlite3.connect(database, timeout=30)) as db, db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        owners[key] = owners.get(key, 0) + 1
        try:
            yield db
        finally:
            remaining = owners.get(key, 1) - 1
            if remaining <= 0:
                owners.pop(key, None)
            else:
                owners[key] = remaining


@contextmanager
def encoded_partition(table, row_group_size=None):
    # An anonymous spool lets the research adapter derive the original
    # content-based ID before staging on the destination volume.
    with TemporaryFile() as spool:
        pq.write_table(table, spool, compression="zstd", row_group_size=row_group_size)
        spool.seek(0)
        checksum = hashlib.file_digest(spool, "sha256").hexdigest()
        spool.seek(0)
        yield spool, checksum


def complete_stage(stage, spool):
    """Under the owner lock, reuse a full stage or discard a verified prefix."""
    try:
        info = stage.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise CatalogIntegrityError("Invalid publication stage")
    with stage.open("rb") as partial:
        if not os.path.samestat(info, os.fstat(partial.fileno())):
            raise CatalogIntegrityError("Publication stage changed")
        while block := partial.read(1024 * 1024):
            if spool.read(len(block)) != block:
                raise CatalogIntegrityError("Publication stage checksum mismatch")
        if not spool.read(1):
            return True
    spool.seek(0)
    stage.unlink()
    return False


def install(spool, checksum, path):
    stage = path.with_name(f".{path.name}.{checksum}.pending")
    if not complete_stage(stage, spool):
        output = stage.open("xb")
        try:
            with output:
                shutil.copyfileobj(spool, output, length=1024*1024)
                output.flush()
                os.fsync(output.fileno())
            verify_artifact(stage, checksum)
        except BaseException:
            stage.unlink(missing_ok=True)
            raise
    # On Windows a reader may briefly hold the destination file without delete sharing.
    for attempt in range(5):
        try:
            os.replace(stage, path)
            break
        except PermissionError:
            if os.name != "nt" or attempt == 4:
                raise
            sleep(0.02)
    verify_artifact(path, checksum)
    if os.name == "posix":
        descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def publish(db, namespace, root, record, spool, *, registered):
    """Stage the intent and return the canonical, first-committed metadata."""
    if not db.in_transaction:
        raise RuntimeError("Partition publication requires an owner transaction")
    if isinstance(db, sqlite3.Connection):
        _install_registry(db)
    return _publish_locked(db, namespace, root, record, spool, registered)


def _install_registry(db):
    db.execute("""CREATE TABLE IF NOT EXISTS partition_publications_v1(
        namespace TEXT NOT NULL CHECK(namespace IN ('fixed','research')),
        legacy_id TEXT NOT NULL, metadata TEXT NOT NULL CHECK(json_valid(metadata)),
        PRIMARY KEY(namespace,legacy_id)) WITHOUT ROWID""")
    for operation in ("UPDATE", "DELETE"):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS publication_v1_no_{operation}
            BEFORE {operation} ON partition_publications_v1 BEGIN
            SELECT RAISE(ABORT,'Immutable partition publication'); END""")


def _publish_locked(db, namespace, root, record, spool, registered):
    key = (namespace, record["id"])
    existing = db.execute("SELECT metadata FROM partition_publications_v1 "
                          "WHERE namespace=? AND legacy_id=?", key).fetchone()
    if existing:
        saved = json.loads(existing[0])
        # The original creation time belongs to the first successful request.
        timestamp = "acquired_utc" if namespace == "fixed" else "created_at"
        if any(saved.get(k) != v for k,v in record.items() if k != timestamp):
            raise CatalogIntegrityError("Partition publication metadata mismatch")
        record = saved
    else:
        db.execute("INSERT INTO partition_publications_v1 VALUES(?,?,?)",
                   (*key, json.dumps(record,sort_keys=True,separators=(",",":"))))
    relative = Path(record["relative_path"])
    root = root.resolve()
    if namespace == "fixed":
        if relative.parts[:1] != ("market-data",):
            raise CatalogIntegrityError("Invalid catalog path")
        relative = Path(*relative.parts[1:])
    if relative.is_absolute() or ".." in relative.parts:
        raise CatalogIntegrityError("Invalid catalog path")
    path = root / relative
    if not path.resolve().is_relative_to(root) or path.is_symlink():
        raise CatalogIntegrityError("Invalid catalog path")
    if existing or registered or path.exists():
        verify_artifact(path, record["sha256"])
    else:
        path.parent.mkdir(parents=True,exist_ok=True)
        install(spool, record["sha256"], path)
    return record


def reconcile_dangling_receipts(root, engine, publication_database=None):
    """Idempotently register dangling fixed receipts left after a crash between DB commits.

    Follows the canonical lock order: trading.sqlite3 (8347602) -> tradeforge.sqlite3 (8347601).
    """
    from sqlalchemy import MetaData, Table, insert, select

    root = Path(root).resolve()
    publication_database = (
        Path(publication_database) if publication_database is not None
        else root / "research/tradeforge.sqlite3"
    )
    table = Table("dataset_versions", MetaData(), autoload_with=engine)
    columns = [c for c in table.c if c.name != "_tf_rowid"]
    recovered = []
    already_registered = []
    with engine.begin() as connection:
        assert_catalog_lock_order(publication_database)
        if connection.dialect.name == "postgresql":
            connection.exec_driver_sql(f"SELECT pg_advisory_xact_lock({CATALOG_WRITER})")
        else:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        with catalog_transaction(publication_database, connection) as db:
            if isinstance(db, sqlite3.Connection):
                exists = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='partition_publications_v1'"
                ).fetchone()
                receipts = (
                    db.execute(
                        "SELECT legacy_id, metadata FROM partition_publications_v1 "
                        "WHERE namespace=? ORDER BY legacy_id",
                        ("fixed",),
                    ).fetchall()
                    if exists else []
                )
            else:
                receipts = db.execute(
                    "SELECT legacy_id, metadata FROM partition_publications_v1 "
                    "WHERE namespace=? ORDER BY legacy_id",
                    ("fixed",),
                ).fetchall()
            market_root = root / "market-data"
            for legacy_id, raw_metadata in receipts:
                saved = json.loads(raw_metadata)
                if not isinstance(saved, dict) or saved.get("id") != legacy_id:
                    raise CatalogIntegrityError("Partition publication receipt ID mismatch")
                try:
                    raw_relative = saved["relative_path"]
                    checksum = saved["sha256"]
                except KeyError as error:
                    raise CatalogIntegrityError(f"Partition publication receipt missing {error.args[0]}") from error
                if not isinstance(raw_relative, str) or not isinstance(checksum, str):
                    raise CatalogIntegrityError("Partition publication receipt metadata invalid")
                relative = Path(raw_relative)
                if (len(relative.parts) < 2 or relative.parts[:1] != ("market-data",)
                        or relative.is_absolute() or ".." in relative.parts):
                    raise CatalogIntegrityError("Invalid catalog path")
                if market_root.is_symlink():
                    raise CatalogIntegrityError("Invalid catalog path")
                current = market_root
                for part in relative.parts[1:]:
                    current = current / part
                    if current.is_symlink():
                        raise CatalogIntegrityError("Invalid catalog path")
                artifact = root / relative
                try:
                    resolved = artifact.resolve()
                except OSError as error:
                    raise CatalogIntegrityError("Invalid catalog path") from error
                if not resolved.is_relative_to(market_root):
                    raise CatalogIntegrityError("Invalid catalog path")
                existing = connection.execute(
                    select(*columns).where(table.c.id == legacy_id)
                ).mappings().one_or_none()
                if existing is not None:
                    if any(dict(existing).get(k) != v for k, v in saved.items()):
                        raise CatalogIntegrityError("Partition publication metadata mismatch")
                    already_registered.append(legacy_id)
                    continue
                verify_artifact(artifact, checksum)
                connection.execute(insert(table).values(**saved))
                recovered.append(legacy_id)
    return {
        "recovered": recovered,
        "already_registered": already_registered,
        "total_receipts": len(receipts),
    }
