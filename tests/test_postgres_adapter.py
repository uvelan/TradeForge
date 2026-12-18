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


def test_batch_named_rows_keep_first_item_and_boolean_conversion():
    from tradeforge.pg_research import bind_many
    sql, rows = bind_many("INSERT INTO samples VALUES(:seq,:flag)",
                          (dict(seq=i,flag=bool(i)) for i in range(2)))
    assert sql == "INSERT INTO samples VALUES(%(seq)s,%(flag)s)"
    data = list(rows)
    assert data == [{"seq":0,"flag":0},{"seq":1,"flag":1}]
    assert type(data[0]["flag"]) is int
    sql, rows = bind_many("INSERT INTO samples VALUES(?,?)", iter([(1,True),(2,False)]))
    assert sql.endswith("(%s,%s)") and list(rows) == [(1,1),(2,0)]


def test_activation_fences_missing_or_replaced_marker(tmp_path):
    from tradeforge.postgres import MARK, bound_store
    from scripts.postgres_cutover import activate_profile
    path = tmp_path / "store"
    path.write_bytes(b"original data")
    def release():
        with pytest.raises(RuntimeError,match="incomplete"):
            bound_store(path, "research",tmp_path)
    activate_profile({"research":path},tmp_path/"active.json",release)
    assert path.read_bytes()==MARK and bound_store(path,"research",tmp_path)
    old, = tmp_path.glob("store.pre-postgres-*")
    assert old.read_bytes()==b"original data"
    path.write_bytes(b"wrong profile")
    with pytest.raises(RuntimeError,match="marker"):
        bound_store(path,"research",tmp_path)
    path.unlink()
    with pytest.raises(RuntimeError,match="marker"):
        bound_store(path,"research",tmp_path)


@pytest.mark.parametrize("stage",[1,2,3])
def test_partial_cutover_restores_all_originals(tmp_path,monkeypatch,stage):
    from scripts import postgres_cutover as cut
    paths = {name:tmp_path/name for name in ("research","catalog","cache")}
    for name,path in paths.items():
        path.write_bytes(name.encode())
    replace = cut.os.replace
    def fail(source,target):
        if target==list(paths.values())[stage-1] and source.suffix==".pending":
            raise OSError("injected interruption")
        replace(source,target)
    monkeypatch.setattr(cut.os,"replace",fail)
    with pytest.raises(OSError,match="injected"):
        cut.activate_profile(paths,tmp_path/"active.json")
    assert set(tmp_path.iterdir())==set(paths.values())
    assert all(path.read_bytes()==name.encode() for name,path in paths.items())


def test_fresh_registry_and_reject_missing_evidence_trigger():
    from research_backend.app.db import initialize_sqlite
    from scripts.postgres_migrate import source_spec,source_rows
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory=sqlite3.Row
        initialize_sqlite(db)
        db.row_factory=None
        spec=source_spec(db,"research")
        name="partition_publications_v1"
        assert not list(source_rows(db,name,spec["tables"][name]))
        assert len([t for t in spec["triggers"] if t[1]==name])==2
        db.execute("DROP TRIGGER protect_paper_events_update")
        with pytest.raises(ValueError,match="protections"):
            source_spec(db,"research")
