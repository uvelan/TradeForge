"""Crash the real publishers at filesystem and SQLite boundaries, then retry."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from research_backend.app import db, storage
from tradeforge import publication
from tradeforge.catalog import Catalog, CatalogIntegrityError
from tradeforge.database import open_database
from tradeforge.market import Simulator, Timeframe


def configure(root, monkeypatch):
    base = root / "research"
    base.mkdir(exist_ok=True)
    monkeypatch.setattr(db, "DATABASE", base / "tradeforge.sqlite3")
    monkeypatch.setattr(storage, "MARKET_DIR", base / "market")
    db.initialize()


def write(root, lane, connection=None):
    if lane == "research":
        bar = dict(time=900, open=1.1, high=1.2, low=1.0, close=1.1)
        return storage.write_partition("DUKASCOPY", "fixture", "EURUSD", "candles", "M1",
                                       "BID", [bar], connection=connection)["id"]
    engine = open_database(root)
    try:
        return Catalog(root, engine).ingest(Simulator(), "EURUSD", Timeframe.M1, 900, 1080)
    finally:
        engine.dispose()


def counts(root, lane):
    with closing(db.connect()) as owner:
        exists = owner.execute("SELECT 1 FROM sqlite_master WHERE name='partition_publications_v1'").fetchone()
        published = owner.execute("SELECT count(*) FROM partition_publications_v1 WHERE namespace=?",
                                  (lane,)).fetchone()[0] if exists else 0
        if lane == "research":
            return published, owner.execute("SELECT count(*) FROM datasets").fetchone()[0]
    with closing(sqlite3.connect(root/"database/trading.sqlite3")) as fixed:
        return published, fixed.execute("SELECT count(*) FROM dataset_versions").fetchone()[0]


def read(root, lane, key):
    if lane == "research":
        record = db.one("SELECT * FROM datasets WHERE id=?", (key,))
        return record, storage.read_partition(record)
    engine = open_database(root)
    try:
        result = Catalog(root,engine).read(key,1080)
        return result["dataset"], result["candles"]
    finally:
        engine.dispose()


def child():
    root, lane, point = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    db.DATABASE = root/"research/tradeforge.sqlite3"
    storage.MARKET_DIR = root/"research/market"
    if point == "mid_copy":
        def crash_during_copy(src, dst, **kwargs):
            dst.write(src.read(83))
            dst.flush()
            os.fsync(dst.fileno())
            os._exit(75)
        publication.shutil.copyfileobj = crash_during_copy
    rename = os.replace
    def crash_at_rename(src, dest):
        if point == "before_rename":
            os._exit(75)
        rename(src, dest)
        if point == "after_rename":
            os._exit(75)
    os.replace = crash_at_rename
    if point == "after_owner_commit":
        transaction = publication.owner_transaction
        @contextmanager
        def crash_between_commits(database):
            with transaction(database) as conn:
                yield conn
            os._exit(75)
        publication.owner_transaction = crash_between_commits
    write(root,lane)
    # Publish returned after the actual commit. Lose the reply to the client.
    assert point == "lost_reply"
    os._exit(75)


@pytest.mark.parametrize("lane,point", [
    (lane,point) for lane in ("fixed","research")
    for point in ("before_rename","after_rename","lost_reply")
] + [("fixed","after_owner_commit")])
def test_crash_retry(tmp_path,monkeypatch,lane,point):
    configure(tmp_path,monkeypatch)
    code = "import runpy; runpy.run_path('tests/test_partition_publication.py',run_name='__main__')"
    result = subprocess.run([sys.executable,"-c",code,str(tmp_path),lane,point])
    assert result.returncode == 75
    assert counts(tmp_path,lane) == {"lost_reply":(1,1),"after_owner_commit":(1,0)}.get(point,(0,0))
    files = list(tmp_path.rglob("*.pending" if point=="before_rename" else "*.parquet"))
    assert len(files) == 1
    digest = hashlib.sha256(files[0].read_bytes()).hexdigest()
    if point == "lost_reply":
        record, = db.rows("SELECT metadata FROM partition_publications_v1 WHERE namespace=?", (lane,))
        original = json.loads(record["metadata"])
        assert read(tmp_path,lane,original["id"])[0] == original
    key = write(tmp_path,lane)
    assert write(tmp_path,lane) == key
    record, bars = read(tmp_path,lane,key)
    assert counts(tmp_path,lane) == (1,1) and record["sha256"] == digest
    assert [bar["time"] for bar in bars] == ([900,960,1020] if lane=="fixed" else [900])
    assert list(tmp_path.rglob("*.pending")) == []
    assert hashlib.sha256(next(tmp_path.rglob("*.parquet")).read_bytes()).hexdigest() == digest
    assert json.loads(db.one("SELECT metadata FROM partition_publications_v1")["metadata"]) == record


@pytest.mark.parametrize("lane", ["fixed","research"])
@pytest.mark.parametrize("failure", ["disk-full","checksum"])
def test_stage_failure(tmp_path,monkeypatch,lane,failure):
    configure(tmp_path,monkeypatch)
    def damage(src,dst,**_):
        dst.write(b"partial")
        if failure == "disk-full":
            raise OSError(errno.ENOSPC, "fixture disk full")
    with monkeypatch.context() as patch:
        patch.setattr(publication.shutil,"copyfileobj",damage)
        with pytest.raises((OSError,CatalogIntegrityError,RuntimeError),
                           match="disk full" if failure=="disk-full" else "checksum mismatch"):
            write(tmp_path,lane)
    assert counts(tmp_path,lane) == (0,0)
    assert not list(tmp_path.rglob("*.parquet")) and not list(tmp_path.rglob("*.pending"))
    key = write(tmp_path,lane)
    assert read(tmp_path,lane,key)[1] and counts(tmp_path,lane) == (1,1)


@pytest.mark.parametrize("lane", ["fixed", "research"])
def test_torn_stage(tmp_path, monkeypatch, lane):
    reference = tmp_path / "reference"
    reference.mkdir()
    configure(reference, monkeypatch)
    ref_key = write(reference, lane)
    ref_record, ref_rows = read(reference, lane, ref_key)
    expected = next(reference.rglob("*.parquet")).read_bytes()

    root = tmp_path / "interrupted"
    root.mkdir()
    configure(root, monkeypatch)
    code = "import runpy; runpy.run_path('tests/test_partition_publication.py',run_name='__main__')"
    result = subprocess.run([sys.executable, "-c", code, str(root), lane, "mid_copy"])
    assert result.returncode == 75
    stage, = root.rglob("*.pending")
    assert stage.read_bytes() == expected[:83] and len(expected) > 83
    assert counts(root, lane) == (0, 0)
    assert not list(root.rglob("*.parquet"))
    assert write(root, lane) == ref_key
    record, rows = read(root, lane, ref_key)
    assert rows == ref_rows and record["sha256"] == ref_record["sha256"]
    assert write(root, lane) == ref_key
    assert read(root, lane, ref_key) == (record, rows)
    assert counts(root, lane) == (1, 1)
    assert not list(root.rglob("*.pending"))
    assert next(root.rglob("*.parquet")).read_bytes() == expected
    print("torn stage recovered", lane, record["sha256"])


def test_caught_failure_inside_import(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    def fail(src, dst, **kwargs):
        dst.write(src.read(83))
        raise OSError(errno.ENOSPC, "stage full")
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE unrelated(value)")
        conn.execute("INSERT INTO unrelated VALUES(123)")
        with monkeypatch.context() as patch:
            patch.setattr(publication.shutil, "copyfileobj", fail)
            with pytest.raises(OSError, match="stage full"):
                write(tmp_path, "research", connection=conn)
    assert db.one("SELECT value FROM unrelated")["value"] == 123
    assert counts(tmp_path, "research") == (0, 0)
    key = write(tmp_path, "research")
    assert write(tmp_path, "research") == key
    assert read(tmp_path, "research", key)[1] and counts(tmp_path, "research") == (1, 1)


def test_caller_rolls_back_successful_publication(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    with db.transaction() as conn:
        key = write(tmp_path, "research", connection=conn)
        assert conn.execute("SELECT count(*) FROM partition_publications_v1").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM datasets").fetchone()[0] == 1
        conn.rollback()
    assert counts(tmp_path, "research") == (0, 0)
    assert write(tmp_path, "research") == key
    assert counts(tmp_path, "research") == (1, 1)


@pytest.mark.parametrize("obstacle", ["directory", "hardlink", "different-bytes", "conflicting-final"])
def test_refuse_unsafe_recovery(tmp_path, monkeypatch, obstacle):
    configure(tmp_path, monkeypatch)
    with db.transaction() as conn:
        write(tmp_path, "research", connection=conn)
        conn.rollback()
    final, = tmp_path.rglob("*.parquet")
    original = final.read_bytes()
    checksum = hashlib.sha256(original).hexdigest()
    stage = final.with_name(f".{final.name}.{checksum}.pending")
    final.unlink()
    if obstacle == "directory":
        stage.mkdir()
    elif obstacle == "hardlink":
        external = tmp_path / "independent-file"
        external.write_bytes(original[:83])
        os.link(external, stage)
    elif obstacle == "different-bytes":
        stage.write_bytes(b"wrong")
    else:
        final.write_bytes(b"wrong")
    with pytest.raises(RuntimeError, match="UNTRUSTED"):
        write(tmp_path, "research")
    assert counts(tmp_path, "research") == (0, 0)
    if obstacle == "conflicting-final":
        assert final.read_bytes() == b"wrong"
    elif obstacle == "hardlink":
        assert stage.samefile(external) and external.read_bytes() == original[:83]
    elif obstacle == "directory":
        assert stage.is_dir()
    else:
        assert stage.read_bytes() == b"wrong"


def test_sqlite_full_aborts_outer_import(tmp_path,monkeypatch):
    configure(tmp_path,monkeypatch)
    with pytest.raises(sqlite3.OperationalError,match="full"):
        with db.transaction() as conn:
            conn.execute("CREATE TABLE import_payload(data BLOB)")
            limit = conn.execute("PRAGMA page_count").fetchone()[0] + 8
            conn.execute(f"PRAGMA max_page_count={limit}")
            conn.execute("BEGIN IMMEDIATE")
            key = write(tmp_path,"research",connection=conn)
            conn.execute("INSERT INTO import_payload VALUES(zeroblob(1000000))")
    assert counts(tmp_path,"research") == (0,0)
    assert write(tmp_path,"research") == key
    assert counts(tmp_path,"research") == (1,1)


def test_two_adapters_share_one_owner_under_duplicate_delivery(tmp_path,monkeypatch):
    configure(tmp_path,monkeypatch)
    engine = open_database(tmp_path)
    try:
        catalog = Catalog(tmp_path,engine)
        def submit(lane):
            if lane == "fixed":
                return catalog.ingest(Simulator(),"EURUSD",Timeframe.M1,900,1080)
            return write(tmp_path,lane)
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(submit, ["fixed","research"]*2))
    finally:
        engine.dispose()
    assert results[:2] == results[2:]
    assert counts(tmp_path,"fixed") == counts(tmp_path,"research") == (1,1)
    assert len(db.rows("SELECT * FROM partition_publications_v1")) == 2
    with pytest.raises(sqlite3.IntegrityError,match="Immutable partition publication"):
        with db.transaction() as conn:
            conn.execute("DELETE FROM partition_publications_v1")
    assert len(db.rows("SELECT * FROM partition_publications_v1")) == 2


def test_historical_fixed_id_and_source_hash(tmp_path,monkeypatch):
    from types import ModuleType
    configure(tmp_path,monkeypatch)
    path = "tradeforge/catalog.py"
    historical = ModuleType("tradeforge.phase_b_catalog")
    historical.__package__ = "tradeforge"
    source = subprocess.check_output(["git","show","a632a002d82162a50079c188aba1a5e507ccc2c4:"+path])
    exec(compile(source,path,"exec"),historical.__dict__)
    engine = open_database(tmp_path)
    try:
        catalog = historical.Catalog(tmp_path,engine)
        key = catalog.ingest(Simulator(),"EURUSD",Timeframe.M1,900,1080)
        old = catalog.read(key,1080)
    finally:
        engine.dispose()
    assert counts(tmp_path,"fixed") == (0,1)
    path = tmp_path/old["dataset"]["relative_path"]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert write(tmp_path,"fixed") == key
    assert read(tmp_path,"fixed",key) == (old["dataset"],old["candles"])
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest == old["dataset"]["sha256"]
    print("historical_fixed",key,digest)


def test_lock_order_enforced_trading_before_tradeforge(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    owner_db = tmp_path / "research/tradeforge.sqlite3"
    engine = open_database(tmp_path)
    try:
        catalog = Catalog(tmp_path, engine)
        with publication.owner_transaction(owner_db):
            with pytest.raises(RuntimeError, match="Lock order violation"):
                publication.assert_catalog_lock_order(owner_db)
            with pytest.raises(RuntimeError, match="Lock order violation"):
                catalog.ingest(Simulator(), "EURUSD", Timeframe.M1, 900, 1080)
        with engine.connect() as conn:
            assert not conn.in_transaction()
            with pytest.raises(RuntimeError, match="Catalog write transaction must be held"):
                with publication.catalog_transaction(owner_db, conn):
                    pass
    finally:
        engine.dispose()
    assert counts(tmp_path, "fixed") == (0, 0)


def test_reconcile_dangling_receipt_after_owner_commit_is_idempotent(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    code = "import runpy; runpy.run_path('tests/test_partition_publication.py',run_name='__main__')"
    result = subprocess.run([sys.executable, "-c", code, str(tmp_path), "fixed", "after_owner_commit"])
    assert result.returncode == 75
    assert counts(tmp_path, "fixed") == (1, 0)
    receipt = json.loads(db.one("SELECT metadata FROM partition_publications_v1 WHERE namespace='fixed'")["metadata"])
    key = receipt["id"]

    engine = open_database(tmp_path)
    try:
        catalog = Catalog(tmp_path, engine)
        first = catalog.reconcile_publications()
        assert first == {"recovered": [key], "already_registered": [], "total_receipts": 1}
        assert counts(tmp_path, "fixed") == (1, 1)
        second = catalog.reconcile_publications()
        assert second == {"recovered": [], "already_registered": [key], "total_receipts": 1}
        assert counts(tmp_path, "fixed") == (1, 1)
    finally:
        engine.dispose()
    assert write(tmp_path, "fixed") == key
    assert counts(tmp_path, "fixed") == (1, 1)
    record, bars = read(tmp_path, "fixed", key)
    assert record == receipt and [bar["time"] for bar in bars] == [900, 960, 1020]


def test_reconcile_dangling_receipt_rejects_corrupt_artifact(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    code = "import runpy; runpy.run_path('tests/test_partition_publication.py',run_name='__main__')"
    result = subprocess.run([sys.executable, "-c", code, str(tmp_path), "fixed", "after_owner_commit"])
    assert result.returncode == 75
    artifact, = tmp_path.rglob("*.parquet")
    artifact.write_bytes(b"corrupted")
    engine = open_database(tmp_path)
    try:
        with pytest.raises(CatalogIntegrityError, match="checksum mismatch"):
            Catalog(tmp_path, engine).reconcile_publications()
    finally:
        engine.dispose()
    assert counts(tmp_path, "fixed") == (1, 0)


def test_reconcile_empty_store_without_registry_table(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    engine = open_database(tmp_path)
    try:
        result = Catalog(tmp_path, engine).reconcile_publications()
    finally:
        engine.dispose()
    assert result == {"recovered": [], "already_registered": [], "total_receipts": 0}


@pytest.mark.parametrize("bad_meta,match", [
    ({"id": "wrong"}, "ID mismatch"),
    ({"id": "id1", "sha256": "0" * 64}, "missing relative_path"),
    ({"id": "id1", "relative_path": "market-data/aa/x.parquet"}, "missing sha256"),
    ({"id": "id1", "relative_path": "market-data/../evil.parquet", "sha256": "0" * 64}, "Invalid catalog path"),
    ({"id": "id1", "relative_path": "other/aa/x.parquet", "sha256": "0" * 64}, "Invalid catalog path"),
    ({"id": "id1", "relative_path": "market-data", "sha256": "0" * 64}, "Invalid catalog path"),
])
def test_reconcile_dangling_receipt_rejects_malformed_metadata(tmp_path, monkeypatch, bad_meta, match):
    configure(tmp_path, monkeypatch)
    with publication.owner_transaction(tmp_path / "research/tradeforge.sqlite3") as owner:
        publication._install_registry(owner)
        owner.execute("INSERT INTO partition_publications_v1 VALUES('fixed','id1',?)", (json.dumps(bad_meta),))
    engine = open_database(tmp_path)
    try:
        with pytest.raises(CatalogIntegrityError, match=match):
            Catalog(tmp_path, engine).reconcile_publications()
    finally:
        engine.dispose()
    assert counts(tmp_path, "fixed") == (1, 0)


def test_reconcile_dangling_receipt_rejects_intermediate_symlink(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    meta = {"id": "sym1", "relative_path": "market-data/ab/sym1.parquet", "sha256": "0" * 64}
    with publication.owner_transaction(tmp_path / "research/tradeforge.sqlite3") as owner:
        publication._install_registry(owner)
        owner.execute("INSERT INTO partition_publications_v1 VALUES('fixed','sym1',?)", (json.dumps(meta),))
    real_is_symlink = Path.is_symlink
    target_parent = os.path.normcase(os.path.normpath((tmp_path / "market-data/ab").resolve()))
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: True if os.path.normcase(os.path.normpath(self)) == target_parent else real_is_symlink(self),
    )
    engine = open_database(tmp_path)
    try:
        with pytest.raises(CatalogIntegrityError, match="Invalid catalog path"):
            Catalog(tmp_path, engine).reconcile_publications()
    finally:
        engine.dispose()
    assert counts(tmp_path, "fixed") == (1, 0)


def test_install_windows_retry_and_exhaustion(tmp_path, monkeypatch):
    from io import BytesIO

    payload = b"tradeforge-parquet-fixture"
    checksum = hashlib.sha256(payload).hexdigest()
    target = tmp_path / "fixture.parquet"
    stage = target.with_name(f".{target.name}.{checksum}.pending")
    real_replace = os.replace
    sleeps = []
    attempts = []

    monkeypatch.setattr(publication.os, "name", "nt")
    monkeypatch.setattr(publication, "sleep", lambda seconds: sleeps.append(seconds))

    def transient_replace(src, dst):
        attempts.append((src, dst))
        if len(attempts) < 5:
            raise PermissionError("sharing violation")
        real_replace(src, dst)

    monkeypatch.setattr(publication.os, "replace", transient_replace)
    publication.install(BytesIO(payload), checksum, target)
    assert len(attempts) == 5 and sleeps == [0.02] * 4
    assert target.read_bytes() == payload and not stage.exists()

    # Exhaust all 5 attempts: raise PermissionError and preserve verified stage for retry.
    target2 = tmp_path / "exhaust.parquet"
    stage2 = target2.with_name(f".{target2.name}.{checksum}.pending")
    attempts.clear()
    sleeps.clear()

    def always_deny(src, dst):
        attempts.append((src, dst))
        raise PermissionError("persistent sharing violation")

    monkeypatch.setattr(publication.os, "replace", always_deny)
    with pytest.raises(PermissionError, match="persistent sharing violation"):
        publication.install(BytesIO(payload), checksum, target2)
    assert len(attempts) == 5 and sleeps == [0.02] * 4
    assert not target2.exists() and stage2.read_bytes() == payload

    # Non-Windows fails immediately without waiting.
    monkeypatch.setattr(publication.os, "name", "posix")
    target3 = tmp_path / "posix.parquet"
    attempts.clear()
    sleeps.clear()
    with pytest.raises(PermissionError):
        publication.install(BytesIO(payload), checksum, target3)
    assert len(attempts) == 1 and sleeps == []


if __name__ == "__main__":
    child()
