"""Portable contract checks. scripts.verify_postgres exercises live PostgreSQL on a restore."""
from contextlib import closing
from types import SimpleNamespace
import sqlite3

import pytest

from scripts.postgres_migrate import digest_rows, sqlite_meta
from tradeforge.pg_research import bind, row_factory, write_sql
from tradeforge.pg_snapshot import projection


def test_parameter_binding_preserves_paths_and_sql_literals():
    query, args = bind("SELECT '?''s', '%OK%', ? WHERE x=?", ("x';--", True))
    assert query == "SELECT '?''s', '%%OK%%', %s WHERE x=%s"
    assert args == ("x';--", 1)
    query, params = bind("SELECT :name, 'x:s', 1::numeric", {"name": "%"})
    assert query == "SELECT %(name)s, 'x:s', 1::numeric"
    assert params["name"] == "%"


def test_application_never_exposes_storage_identity():
    cur = SimpleNamespace(description=[SimpleNamespace(name=n) for n in ("id","blob","_tf_rowid")])
    row = row_factory(cur)(["key",b"\x00\xff",123])
    assert dict(row) == {"id":"key","blob":b"\x00\xff"}
    assert row[0] == row["id"] and len(row) == 2


def test_projection_preserves_implicit_and_explicit_keys():
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.executescript("""
        CREATE TABLE parent(id TEXT PRIMARY KEY, label TEXT);
        CREATE TABLE child(seq INTEGER PRIMARY KEY AUTOINCREMENT,ref TEXT REFERENCES parent(id));
        CREATE TABLE detail(k TEXT,n INTEGER,PRIMARY KEY(n,k)) WITHOUT ROWID;
        """)
        meta = sqlite_meta(conn)
        tables = meta["tables"]
        assert projection(tables["parent"]) == ("id,label,rowid","id,label,_tf_rowid","_tf_rowid")
        assert projection(tables["child"]) == ("seq,ref","seq,ref","seq")
        assert projection(tables["detail"]) == ("k,n","k,n","n,k")
        assert meta["fk"][0]["target"] == "parent"


def test_type_and_row_order_affect_hash():
    values = [[(1,)], [("1",)], [(b"1",)], [(None,)], [("None",)], [(1,2)], [(2,1)]]
    assert len({digest_rows(rows)[1] for rows in values}) == len(values)


def test_corrupt_or_orphaned_source_is_rejected():
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.executescript("""
        PRAGMA foreign_keys=OFF;
        CREATE TABLE p(id TEXT PRIMARY KEY);
        CREATE TABLE c(id TEXT PRIMARY KEY REFERENCES p(id));
        INSERT INTO c VALUES('orphan');
        """)
        with pytest.raises(ValueError,match="Damaged source"):
            sqlite_meta(conn)


def test_upserts_and_arrival_sequence():
    assert write_sql("INSERT OR IGNORE INTO t VALUES(?)") == "INSERT INTO t VALUES(?) ON CONFLICT DO NOTHING"
    assert "ON CONFLICT(key) DO UPDATE" in write_sql("INSERT OR REPLACE INTO desk_policy VALUES(?,?)")
    assert write_sql("INSERT INTO arrival_observations(x) VALUES(?)").endswith("RETURNING sequence")
