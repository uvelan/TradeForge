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


def test_migration_accepts_pre_receipt_backups_but_rejects_damaged_receipt_tables():
    from research_backend.app.db import initialize_sqlite
    from scripts.postgres_migrate import source_rows, source_spec

    name = "ai_review_submissions"
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        initialize_sqlite(db)
        db.row_factory = None
        expected = source_spec(db, "research")
        db.execute("DROP TRIGGER protect_ai_review_submissions_update")
        with pytest.raises(ValueError, match="protections"):
            source_spec(db, "research")
        db.execute("DROP TABLE ai_review_submissions")
        db.execute("PRAGMA query_only=ON")
        spec = source_spec(db, "research")
        assert spec["tables"][name] == expected["tables"][name]
        for key in ("indexes", "triggers", "fk"):
            assert sorted(map(str, spec[key])) == sorted(map(str, expected[key]))
        assert not list(source_rows(db, name, spec["tables"][name]))
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone()


def test_write_sql_case_when_and_case_insensitive_arrival_insert():
    rewritten = write_sql(
        "UPDATE historical_worker_state SET owner=CASE WHEN ? THEN NULL WHEN :alt THEN 'x' ELSE owner END, "
        "note='CASE WHEN ? THEN END', -- don't desync ' CASE WHEN ? THEN\n"
        "flag=CASE WHEN ? THEN /* can't touch ? */ CASE WHEN :done THEN 1 ELSE 0 END ELSE 2 END"
    )
    assert "CASE WHEN (? <> 0) THEN NULL WHEN (:alt <> 0) THEN 'x' ELSE owner END" in rewritten
    assert "note='CASE WHEN ? THEN END'" in rewritten
    assert "-- don't desync ' CASE WHEN ? THEN" in rewritten
    assert "CASE WHEN (? <> 0) THEN /* can't touch ? */ CASE WHEN (:done <> 0) THEN 1 ELSE 0 END ELSE 2 END" in rewritten
    assert write_sql("insert into arrival_observations(x) values(?)").endswith("RETURNING sequence")
    assert write_sql("INSERT OR IGNORE INTO arrival_observations(x) VALUES(?)").endswith(
        "ON CONFLICT DO NOTHING RETURNING sequence"
    )
    assert write_sql("Insert  Into arrival_observations(x) Values(?) RETURNING sequence").count("RETURNING") == 1
    assert "RETURNING" not in write_sql("insert into arrival_observations_other(x) values(?)")

    # Comment containing an apostrophe must not desync parameter binding.
    bound_sql, bound_args = bind("SELECT ? -- don't touch ?\n/* won't touch :x */ , ?", (1, 2))
    assert bound_sql == "SELECT %s -- don't touch ?\n/* won't touch :x */ , %s"
    assert bound_args == (1, 2)


def test_cursor_arrival_insert_case_insensitive_sets_lastrowid():
    from tradeforge.pg_research import Cursor

    class FakeResult:
        def __init__(self, row):
            self._row = row

        def fetchone(self):
            return self._row

    class FakeConn:
        def __init__(self, row):
            self._row = row

        def _run(self, sql, args):
            return FakeResult(self._row)

    cur = Cursor(FakeConn((42,)))
    cur.execute("insert into arrival_observations(x) values(?)", (1,))
    assert cur.lastrowid == 42

    cur_ignore = Cursor(FakeConn((77,)))
    cur_ignore.execute("insert or ignore into arrival_observations(x) values(?)", (1,))
    assert cur_ignore.lastrowid == 77

    cur_empty = Cursor(FakeConn(None))
    cur_empty.execute("INSERT OR IGNORE INTO arrival_observations(x) VALUES(?)", (1,))
    assert cur_empty.lastrowid is None


def test_research_close_invalidates_pool_handle_when_rollback_raises():
    from unittest.mock import Mock
    from tradeforge import pg_research

    conn = pg_research.Research.__new__(pg_research.Research)
    conn.pg = SimpleNamespace(
        closed=False,
        info=SimpleNamespace(transaction_status=pg_research.TransactionStatus.INTRANS),
        execute=Mock(side_effect=RuntimeError("rollback boom")),
        close=Mock(),
    )
    conn.handle = Mock()
    conn.locked = True
    with pytest.raises(RuntimeError, match="rollback boom"):
        conn.close()
    conn.handle.invalidate.assert_called_once_with()
    conn.handle.close.assert_called_once_with()


def test_research_executemany_closes_cursor_on_success_and_error():
    from contextlib import contextmanager
    import psycopg
    from tradeforge import pg_research

    events = []

    class FakeCursor:
        def __init__(self, rowcount, statusmessage="", error=None):
            self.rowcount = rowcount
            self.statusmessage = statusmessage
            self._error = error
            self.closed = False

        def executemany(self, sql, rows):
            events.append(("executemany", sql, list(rows)))
            if self._error is not None:
                raise self._error

    def make_pg(cursor):
        @contextmanager
        def open_cursor():
            try:
                yield cursor
            finally:
                # Mirror psycopg.Cursor.__exit__ calling _reset(), which clears rowcount to -1.
                cursor.closed = True
                cursor.rowcount = -1
                events.append(("closed",))

        return SimpleNamespace(cursor=open_cursor)

    conn = pg_research.Research.__new__(pg_research.Research)
    conn.total_changes = 0
    conn._write = lambda: None
    ok_cur = FakeCursor(rowcount=2, statusmessage="INSERT 0 2")
    conn.pg = make_pg(ok_cur)
    result = conn.executemany("INSERT INTO t VALUES(?)", [(1,), (2,)])
    assert result.closed is True
    assert result.rowcount == 2
    assert result.statusmessage == "INSERT 0 2"
    assert ok_cur.closed is True and ok_cur.rowcount == -1
    assert conn.total_changes == 2
    assert ("closed",) in events

    err_cur = FakeCursor(rowcount=0, error=psycopg.OperationalError("boom"))
    conn.pg = make_pg(err_cur)
    with pytest.raises(sqlite3.OperationalError):
        conn.executemany("INSERT INTO t VALUES(?)", [(1,)])
    assert err_cur.closed


def test_busy_timeout_zero_maps_to_1ms_and_reemits_in_transaction():
    from tradeforge import pg_research

    executed = []

    def make_conn(status):
        conn = pg_research.Research.__new__(pg_research.Research)
        conn.lock_ms = 10000
        conn.locked = False
        conn.functions = []
        conn.total_changes = 0
        conn.pg = SimpleNamespace(
            info=SimpleNamespace(transaction_status=status),
            execute=lambda sql, args=(): executed.append(sql) or SimpleNamespace(),
        )
        return conn

    idle = make_conn(pg_research.TransactionStatus.IDLE)
    idle._run("PRAGMA busy_timeout=0", ())
    assert idle.lock_ms == 1
    assert executed == ["SELECT 1"]

    executed.clear()
    active = make_conn(pg_research.TransactionStatus.INTRANS)
    active._run("PRAGMA busy_timeout=0", ())
    assert active.lock_ms == 1
    assert executed == ["SET LOCAL lock_timeout = '1ms'", "SELECT 1"]

    executed.clear()
    active._run("PRAGMA busy_timeout = 250", ())
    assert active.lock_ms == 250
    assert executed == ["SET LOCAL lock_timeout = '250ms'", "SELECT 1"]


def test_legacy_read_closes_memory_sqlite_connection_and_spec_lock(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    import time
    from tradeforge import pg_research

    closed = []
    real_connect = sqlite3.connect

    class SpyConnection:
        def __init__(self, inner):
            object.__setattr__(self, "_inner", inner)

        def close(self):
            closed.append(True)
            return self._inner.close()

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def __setattr__(self, name, value):
            setattr(self._inner, name, value)

    spec = {"tables": {"items": {"ddl": "CREATE TABLE items(id INTEGER PRIMARY KEY, val TEXT)", "columns": ["id", "val"], "rowid": False, "pk": ["id"]}}, "views": []}

    def fake_copy(pg, schema, local, name, table):
        local.execute("INSERT INTO items VALUES(1, 'hello')")

    rollbacks = []
    conn = pg_research.Research.__new__(pg_research.Research)
    conn.functions = []
    conn.pg = SimpleNamespace(
        info=SimpleNamespace(transaction_status=pg_research.TransactionStatus.IDLE),
        execute=lambda sql, args=(): None,
    )
    conn.rollback = lambda: rollbacks.append(True)

    with monkeypatch.context() as patch:
        patch.setattr(pg_research.sqlite3, "connect", lambda *a, **kw: SpyConnection(real_connect(*a, **kw)))
        patch.setattr(pg_research, "schema_spec", lambda pg: spec)
        patch.setattr(pg_research, "copy_rows", fake_copy)

        cur = conn._legacy_read("SELECT id, val FROM items", ())
        assert len(closed) == 1
        assert rollbacks == [True]
        row = cur.fetchone()
        assert dict(row) == {"id": 1, "val": "hello"}
        assert cur.fetchone() is None
        cur.close()

        closed.clear()
        rollbacks.clear()
        with pytest.raises(sqlite3.OperationalError):
            conn._legacy_read("SELECT missing_col FROM items", ())
        assert len(closed) == 1
        assert rollbacks == [True]

    # Verify schema_spec initializes once under concurrent callers.
    calls = []
    barrier = threading.Barrier(4)

    def slow_metadata(pg, schema):
        calls.append(schema)
        time.sleep(0.02)
        return (spec, {})

    monkeypatch.setattr(pg_research, "_spec", None)
    monkeypatch.setattr(pg_research, "metadata", slow_metadata)

    def call_spec(_):
        barrier.wait()
        return pg_research.schema_spec(object())

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(call_spec, range(4)))
    assert len(calls) == 1
    assert all(r is results[0] for r in results)


def test_hot_queries_bypass_legacy_read(monkeypatch, tmp_path):
    from contextlib import contextmanager
    from research_backend.app import automation_routes, db, lab_worker, operations, recording_hub
    from tradeforge import pg_research

    executed = []
    via_conn = []

    class FakePGCur:
        def __init__(self, rows):
            self._rows = rows

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, args=()):
            executed.append(sql)

        def fetchall(self):
            return self._rows

    class FakePG:
        def cursor(self):
            return FakePGCur([])

        def execute(self, sql, args=()):
            executed.append(sql)
            return SimpleNamespace(fetchone=lambda: (123,))

    class FakeResearch(pg_research.Research):
        def __init__(self):
            self.pg = FakePG()
            self.functions = []
            self.total_changes = 0
            self.lock_ms = 10000
            self.locked = False

        def _legacy_read(self, query, args):
            raise AssertionError(f"Hot query unexpectedly hit _legacy_read: {query}")

        def execute(self, sql, args=()):
            executed.append(sql)
            via_conn.append(sql)
            return self._result(sql)

        def _result(self, sql):
            if "FROM lab_watches" in sql:
                row = {"revision": 1, "config": '{"name":"x"}', "after_session": 0, "daily_utc": None}
                return SimpleNamespace(fetchone=lambda: row)
            if "FROM quote_recordings" in sql and "AS cursor" in sql:
                return iter([])
            if "FROM quote_recordings" in sql:
                return SimpleNamespace(fetchone=lambda: None)
            if "SELECT count(*)" in sql:
                return SimpleNamespace(fetchone=lambda: (0,))
            return SimpleNamespace(fetchone=lambda: None)

    fake = FakeResearch()

    @contextmanager
    def fake_tx():
        yield fake

    monkeypatch.setattr(db, "transaction", fake_tx)
    marker = tmp_path / "tradeforge.sqlite3"
    marker.write_bytes(b"x")
    monkeypatch.setattr(db, "DATABASE", marker)
    monkeypatch.setattr("tradeforge.postgres.active", lambda path, schema: False)
    monkeypatch.setattr(automation_routes, "latest", lambda conn: {"enabled": False})
    monkeypatch.setattr(recording_hub, "snapshot", lambda clock: fake_tx())

    lab_worker.discover()
    operations.feed(fake, 1000)
    operations.health()
    recording_hub.sessions(before=None, archived=False)
    recording_hub.sessions(before=None, archived=True)

    assert any("s._tf_rowid" in q for q in executed)
    assert any("r._tf_rowid" in q for q in executed)
    assert any("a.recording_id IS NULL" in q for q in executed)
    assert any("a.recording_id IS NOT NULL" in q for q in executed)
    assert not any("=?" in q and "a.recording_id IS NOT NULL" in q for q in executed)
    assert any("GROUP BY status" in q for q in executed)
    assert any("jsonb_typeof" in q for q in executed)
    assert all("ROWID" not in q.upper().replace("_TF_ROWID", "") for q in executed)
    assert all(not pg_research.SPECIAL.search(q) for q in via_conn if q.upper().startswith(("SELECT", "WITH")))


def test_case_literal_and_commented_predicate_translation():
    simple = "SELECT CASE 'x' WHEN ? THEN 1 ELSE 0 END"
    assert write_sql(simple) == simple
    searched = "SELECT CASE WHEN /* genuine comment */ ? THEN 1 ELSE 0 END"
    assert write_sql(searched) == searched.replace("?", "(? <> 0)")
    nested = "SELECT CASE WHEN ? THEN CASE 'x' WHEN ? THEN 1 END ELSE 0 END"
    assert write_sql(nested) == nested.replace("?", "(? <> 0)", 1)


def test_aggregate_opt_in_is_exact_and_preserves_fallback():
    from tradeforge.pg_research import _ARCHIVE, _LAB, _TRADES, _native_aggregate

    assert _native_aggregate(_LAB, ()).endswith('COLLATE "C" NULLS FIRST')
    assert _native_aggregate(_TRADES, ()) == _TRADES
    assert _native_aggregate(_TRADES.replace("PLANNED", "planned"), ()) is None
    for args in [(None,), ("x\x00y",), (2,), (), ("x", "y"), {"job": "x"}]:
        assert _native_aggregate(_ARCHIVE, args) is None
    assert _native_aggregate(_ARCHIVE + " LIMIT 1", ("x",)) is None


def test_read_profile_is_bounded_and_never_records_parameters_or_error_text():
    from tradeforge import pg_profile

    assert pg_profile.active() is None
    with pg_profile.profile_reads(1) as outer:
        with pg_profile.measure(outer, "other", "postgres"):
            pass
        with pg_profile.profile_reads() as inner:
            assert pg_profile.active() is inner
        assert pg_profile.active() is outer
        with pytest.raises(ValueError), pg_profile.measure(outer, "other", "projection"):
            raise ValueError("do-not-log")
        assert len(outer) == 1 and outer[0].error == "ValueError"
        assert "do-not-log" not in repr(outer)
    assert pg_profile.active() is None
