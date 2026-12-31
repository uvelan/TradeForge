"""PostgreSQL research transactions and a read-only evaluator for legacy SQLite expressions.

All durable reads and writes go to PostgreSQL. Queries requiring the exact SQLite JSON,
clock, collating or grouping semantics run on transaction-local in-memory projections.
"""
from collections.abc import Mapping
from itertools import chain
import re
import sqlite3
import threading
import psycopg
from psycopg.pq import TransactionStatus
from sqlalchemy.pool import QueuePool

from . import pg_profile
from .postgres import open_pg
from .pg_snapshot import metadata, copy_rows

# All BEGIN IMMEDIATE paths take the same transaction-scoped writer lock.
WRITER = 8347601
POOL = QueuePool(lambda: open_pg("research"),pool_size=8,max_overflow=24,timeout=10,recycle=300)
SPECIAL = re.compile(r"\b(json\w*|smt_knowledge_time|smt_paired_instant|snapshot_matches_id|"
                     r"journal_casefold|instr|printf|glob|collate|strftime|rowid|sqlite_master|"
                     r"ifnull|datetime|group|having|union|except|intersect|like|with|"
                     r"case|cast|iif|group_concat|substr|typeof)\b|\bis\s+\?",re.I)


# Only these exact statements have a differential test on both engines.
# Explicit C ordering reproduces SQLite's binary ordering for status text.
_ARCHIVE = "SELECT status,count(*) n FROM archive_page WHERE job=? GROUP BY status"
_LAB = "SELECT status,count(*) AS n FROM lab_jobs GROUP BY status"
_TRADES = "SELECT COUNT(*) AS total, COUNT(CASE WHEN status='PLANNED' THEN 1 END) AS active FROM trades"
_FAMILIES = {_ARCHIVE: "archive_progress", _LAB: "lab_health", _TRADES: "trade_counts"}


def _native_aggregate(sql, args):
    if sql == _ARCHIVE:
        # Preserve SQLite binding and type errors for unsupported inputs.
        if not (isinstance(args, (tuple, list)) and len(args) == 1
                and type(args[0]) is str and "\x00" not in args[0]):
            return None
    elif sql not in (_LAB, _TRADES) or args != ():
        return None
    if sql == _TRADES:
        return sql
    return sql + ' ORDER BY status COLLATE "C" NULLS FIRST'


class Row(tuple):
    def keys(self):
        return self.names

    def __getitem__(self, key):
        if isinstance(key,str):
            key = self.names.index(key)
        return super().__getitem__(key)


def row_factory(cur):
    if not cur.description:
        return tuple
    columns = [(i,c.name) for i,c in enumerate(cur.description) if c.name != "_tf_rowid"]
    names = tuple(n for _,n in columns)
    def make(values):
        row = Row(values[i] for i,_ in columns)
        row.names = names
        return row
    return make


def parameters(args):
    def value(x):
        return int(x) if isinstance(x, bool) else x
    if isinstance(args, Mapping):
        return {key: value(item) for key, item in args.items()}
    return tuple(value(item) for item in args)


_SQL_NONCODE = re.compile(r"('(?:[^']|'')*'|--[^\n]*|/\*[\s\S]*?\*/)")


def bind(query,args):
    # Preserve literals and comments; pass every user value separately to psycopg.
    parts = _SQL_NONCODE.split(query.replace("%","%%"))
    for i in range(0,len(parts),2):
        parts[i] = re.sub(r"(?<!:):(\w+)",r"%(\1)s",parts[i]) if isinstance(args,Mapping) else parts[i].replace("?","%s")
    return "".join(parts), parameters(args)


def bind_many(sql, rows):
    # Detect mapping versus positional placeholders without losing the first
    # tick or materializing a potentially large generator.
    pending = iter(rows)
    try:
        first = next(pending)
    except StopIteration:
        return sql, ()
    query, values = bind(write_sql(sql), first)
    return query, chain((values,), map(parameters, pending))


class _MemoryCursor:
    """Cursor snapshot allowing the temporary SQLite connection to close immediately.

    Note: column-name lookups on materialized ``Row`` items are case-sensitive,
    unlike ``sqlite3.Row``.
    """

    def __init__(self, cursor):
        self.description = cursor.description
        self.rowcount = cursor.rowcount
        self.arraysize = cursor.arraysize
        self._closed = False
        self._index = 0
        if cursor.description:
            names = tuple(col[0] for col in cursor.description)
            rows = []
            for raw in cursor.fetchall():
                row = Row(raw)
                row.names = names
                rows.append(row)
            self._rows = rows
        else:
            self._rows = []

    def fetchone(self):
        if self._closed:
            raise sqlite3.ProgrammingError("Cannot operate on a closed cursor.")
        if self._index >= len(self._rows):
            return None
        row = self._rows[self._index]
        self._index += 1
        return row

    def fetchmany(self, size=None):
        if self._closed:
            raise sqlite3.ProgrammingError("Cannot operate on a closed cursor.")
        if size is None:
            size = self.arraysize
        end = self._index + max(size, 0)
        chunk = self._rows[self._index:end]
        self._index = min(end, len(self._rows))
        return chunk

    def fetchall(self):
        if self._closed:
            raise sqlite3.ProgrammingError("Cannot operate on a closed cursor.")
        chunk = self._rows[self._index:]
        self._index = len(self._rows)
        return chunk

    def __iter__(self):
        return self

    def __next__(self):
        row = self.fetchone()
        if row is None:
            raise StopIteration
        return row

    def close(self):
        self._closed = True
        self._rows = []


def _lock_timeout_ms(value):
    ms = int(value)
    # PostgreSQL treats 0ms as infinite wait; SQLite treats 0 as fail fast.
    return 1 if ms <= 0 else ms


class _ClosedCursorSnapshot:
    """Result summary captured before closing a psycopg cursor on context exit."""

    __slots__ = ("rowcount", "statusmessage", "closed")

    def __init__(self, rowcount, statusmessage):
        self.rowcount = rowcount
        self.statusmessage = statusmessage
        self.closed = True

    def close(self):
        return None


_ARRIVAL_INSERT = re.compile(r"INSERT\s+(?:OR\s+IGNORE\s+)?INTO\s+arrival_observations\b", re.I)
# Significant SQL tokens; preserve literal/identifier spelling and skip comments.
_CASE_TOKEN = re.compile(
    r"(?P<comment>--[^\n]*|/\*[\s\S]*?\*/)|"
    r"(?P<literal>'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|\[[^\]]*\]|\`[^\`]*\`)|"
    r"(?P<param>\?|:[A-Za-z_]\w*)|(?P<word>[A-Za-z_]\w*)|(?P<other>[^\s])"
)
_BUSY_TIMEOUT_PRAGMA = re.compile(r"^PRAGMA\s+BUSY_TIMEOUT\s*=", re.I)


def _rewrite_case_when_params(query):
    tokens = [t for t in _CASE_TOKEN.finditer(query) if t.lastgroup != "comment"]
    frames = []
    replacements = []
    for i, token in enumerate(tokens):
        if token.lastgroup != "word":
            continue
        word = token.group().upper()
        following = tokens[i+1:i+3]
        if word == "CASE":
            # A simple CASE expression (including literal, identifier, or
            # placeholder) must not have its comparison value rewritten.
            frames.append(bool(following and following[0].lastgroup == "word"
                               and following[0].group().upper() == "WHEN"))
        elif word == "END":
            if frames:
                frames.pop()
        elif (word == "WHEN" and frames and frames[-1] and len(following) == 2
              and following[0].lastgroup == "param" and following[1].lastgroup == "word"
              and following[1].group().upper() == "THEN"):
            param = following[0]
            replacements.append((param.start(), param.end(), f"({param.group()} <> 0)"))
    for start, end, replacement in reversed(replacements):
        query = query[:start] + replacement + query[end:]
    return query


def write_sql(query):
    query = query.strip().rstrip(";")
    if re.match("INSERT OR IGNORE INTO ",query,re.I):
        query = re.sub("INSERT OR IGNORE","INSERT",query,count=1,flags=re.I)+" ON CONFLICT DO NOTHING"
    if query.startswith("INSERT OR REPLACE INTO desk_policy"):
        query = query.replace("INSERT OR REPLACE","INSERT")+" ON CONFLICT(key) DO UPDATE SET payload=excluded.payload"
    query = query.replace("duplicate_starts=duplicate_starts+1","duplicate_starts=automation_runs.duplicate_starts+1")
    query = query.replace("attempts=attempts+1","attempts=ops_backups.attempts+1") if "INTO ops_backups" in query else query
    query = query.replace("heartbeat_ms=max(heartbeat_ms,", "heartbeat_ms=greatest(heartbeat_ms,")
    query = query.replace("r.id IS NOT (SELECT", "r.id IS DISTINCT FROM (SELECT").replace("x.rowid", "x._tf_rowid")
    query = query.replace("blocked=(id<>?)", "blocked=(id<>?)::int")
    if "INTO routine_claim" in query:
        query = query.replace("attempts=attempts+1", "attempts=routine_claim.attempts+1")
        query = query.replace("WHERE receipt IS NULL AND attempts<3 AND expires<=?",
                              "WHERE routine_claim.receipt IS NULL AND routine_claim.attempts<3 AND routine_claim.expires<=?")
    if "INTO journal_entry_context" in query:
        query = query.replace("json_object(", "json_build_object(").replace("json_array(", "json_build_array(")
    query = _rewrite_case_when_params(query)
    if _ARRIVAL_INSERT.match(query) and not re.search(r"\bRETURNING\b", query, re.I):
        query += " RETURNING sequence"
    return query


class Cursor:
    def __init__(self, connection):
        self.connection = connection
        self.inner = None
        self.lastrowid = None

    def execute(self, sql, args=()):
        self.inner = self.connection._run(sql,args)
        if _ARRIVAL_INSERT.match(sql.strip()):
            row = self.inner.fetchone()
            if row is not None:
                self.lastrowid = row[0]
        return self

    def __iter__(self):
        return iter(self.inner)

    def __getattr__(self,name):
        return getattr(self.inner,name)

    def close(self):
        if self.inner is not None:
            self.inner.close()


def readonly_research(path):
    """Use the reader role for the active store and SQLite for frozen archives."""
    from .postgres import active
    if active(path,"research"):
        return Research(path,reader=True)
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)


class Research:
    def __init__(self,path,*,reader=False):
        self.path = path
        self.functions = []
        self.total_changes = 0
        self.lock_ms = 10000
        self.locked = False
        samples = pg_profile.active()
        if not reader and samples is not None:
            with pg_profile.measure(samples, "checkout", "pool"):
                self.handle = POOL.connect()
        else:
            self.handle = None if reader else POOL.connect()
        self.pg = open_pg("research","reader") if reader else self.handle.driver_connection
        try:
            # A dropped connection must never cause an automatic transaction replay.
            if self.pg.closed:
                raise sqlite3.OperationalError("TradeForge PostgreSQL is offline")
            self.pg.execute("SELECT 1")
        except BaseException:
            if self.handle is None:
                self.pg.close()
            else:
                self.handle.invalidate()
            raise

    @property
    def in_transaction(self):
        return self.pg.info.transaction_status != TransactionStatus.IDLE

    def close(self):
        failed = False
        try:
            if self.in_transaction:
                self.rollback()
        except BaseException:
            failed = True
            raise
        finally:
            if self.handle is None:
                self.pg.close()
            else:
                if failed or self.pg.closed or self.in_transaction:
                    self.handle.invalidate()
                self.handle.close()

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        if kind:
            self.rollback()
        else:
            self.commit()

    def _transaction_started(self):
        samples = pg_profile.active()
        self._timing = None if samples is None else (samples, pg_profile.perf_counter_ns())

    def _transaction_ended(self, action):
        timing = getattr(self, "_timing", None)
        self._timing = None
        if timing and timing[0] is pg_profile.active():
            timing[0].append(pg_profile.Measurement(
                action, "transaction", pg_profile.perf_counter_ns() - timing[1]
            ))

    def commit(self):
        # COMMIT on a failed PostgreSQL transaction silently rolls it back.
        if self.pg.info.transaction_status == TransactionStatus.INERROR:
            self.rollback()
            raise sqlite3.OperationalError("PostgreSQL transaction aborted before commit")
        if self.in_transaction:
            self.pg.execute("COMMIT")
            self._transaction_ended("commit")
        self.locked = False

    def rollback(self):
        if self.in_transaction:
            self.pg.execute("ROLLBACK")
            self._transaction_ended("rollback")
        self.locked = False

    def create_function(self,*args,**kwargs):
        self.functions.append((args,kwargs))

    def cursor(self):
        return Cursor(self)

    def execute(self, sql, args=()):
        return self.cursor().execute(sql,args)

    def _write(self):
        if not self.in_transaction:
            self.pg.execute("BEGIN")
            self._transaction_started()
        if not self.locked:
            self.pg.execute(f"SET LOCAL lock_timeout = '{self.lock_ms}ms'")
            self.pg.execute("SELECT pg_advisory_xact_lock(%s)", (WRITER,))
            self.locked = True

    def executemany(self, sql, rows):
        try:
            self._write()
            with self.pg.cursor() as cursor:
                cursor.executemany(*bind_many(sql, rows))
                rowcount = cursor.rowcount
                statusmessage = cursor.statusmessage
                self.total_changes += max(rowcount, 0)
                return _ClosedCursorSnapshot(rowcount, statusmessage)
        except psycopg.Error as error:
            translate(error)

    def _run(self, query, args):
        query = query.strip()
        samples = pg_profile.active()
        if samples is not None and query.upper().startswith(("SELECT", "WITH")):
            with pg_profile.measure(samples, _FAMILIES.get(query, "other"), "postgres") as entry:
                return self._dispatch(query, args, entry)
        return self._dispatch(query, args, None)

    def _dispatch(self, query, args, entry):
        upper = query.upper()
        try:
            if _BUSY_TIMEOUT_PRAGMA.match(upper):
                self.lock_ms = _lock_timeout_ms(query.split("=", 1)[1].strip().rstrip(";"))
                if self.in_transaction:
                    self.pg.execute(f"SET LOCAL lock_timeout = '{self.lock_ms}ms'")
                return self.pg.execute("SELECT 1")
            if upper=="PRAGMA QUICK_CHECK(1)":
                return self.pg.execute("""SELECT CASE WHEN EXISTS (
                    SELECT 1 FROM pg_index i JOIN pg_class c ON i.indrelid=c.oid
                    WHERE c.relnamespace='research'::regnamespace AND NOT (i.indisvalid AND i.indisready))
                    THEN 'invalid index' ELSE 'ok' END""")
            if upper=="PRAGMA FOREIGN_KEY_CHECK":
                return self.pg.execute("""SELECT conname FROM pg_constraint WHERE
                    connamespace='research'::regnamespace AND contype='f' AND NOT convalidated LIMIT 1""")
            if upper=="PRAGMA DATABASE_LIST":
                return self.pg.execute("SELECT 0,'main',%s",(str(self.path),))
            if upper=="BEGIN IMMEDIATE":
                self._write()
                return self.pg.execute("SELECT 1")
            if upper=="BEGIN":
                cursor = self.pg.execute("BEGIN ISOLATION LEVEL REPEATABLE READ")
                self._transaction_started()
                return cursor
            if upper.startswith(("SAVEPOINT ","RELEASE ","ROLLBACK TO ")):
                return self.pg.execute(query)
            if upper.startswith(("SELECT","WITH","PRAGMA TABLE_INFO")):
                if "round(sum(net_r),4)" in query and "json_extract" not in query:
                    query = query.replace("round(sum(net_r),4)", "round(sum(net_r)::numeric,4)::float8")
                elif SPECIAL.search(query) or upper.startswith("PRAGMA") or self.functions[2:]:
                    native = None if self.functions[2:] else _native_aggregate(query, args)
                    if native is None:
                        if entry is not None:
                            entry.route = "projection"
                            return self._legacy_read(query, args, entry)
                        return self._legacy_read(query, args)
                    query = native
            elif upper.startswith(("INSERT","UPDATE","DELETE")):
                self._write()
                query = write_sql(query)
            else:
                raise sqlite3.OperationalError("Unsupported PostgreSQL statement: "+upper.split()[0])
            cur = psycopg.ClientCursor(self.pg,row_factory=row_factory)
            cur.execute(*bind(query,args))
            if upper.startswith(("INSERT","UPDATE","DELETE")):
                self.total_changes += max(cur.rowcount,0)
            return cur
        except psycopg.Error as error:
            translate(error)

    def _legacy_read(self, query, args, entry=None):
        # SQLite's authorizer identifies tables referenced by views, subqueries
        # and CTEs. It never authorizes mutations of the projection by callers.
        local = sqlite3.connect(":memory:")
        own = False
        try:
            local.row_factory = sqlite3.Row
            for fn, kwargs in self.functions:
                local.create_function(*fn, **kwargs)
            own = not self.in_transaction
            if own:
                self.pg.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            spec = schema_spec(self.pg)
            for table in spec["tables"].values():
                local.execute(table["ddl"])
            for view in spec["views"]:
                local.execute(view)
            names = set()

            def record(action, table, field, database, origin):
                if action == sqlite3.SQLITE_READ and table in spec["tables"]:
                    names.add(table)
                return sqlite3.SQLITE_OK

            local.set_authorizer(record)
            local.execute("EXPLAIN " + query, args).close()
            local.set_authorizer(None)
            for name in names:
                copy_rows(self.pg, "research", local, name, spec["tables"][name])
            if entry is not None:
                entry.tables = len(names)
                entry.rows = local.total_changes
                # Allocated SQLite pages include schema and unused space, not wire bytes.
                entry.projection_bytes = (local.execute("PRAGMA page_count").fetchone()[0]
                                          * local.execute("PRAGMA page_size").fetchone()[0])
            local.execute("PRAGMA query_only=ON")
            cursor = local.execute(query, args)
            try:
                return _MemoryCursor(cursor)
            finally:
                cursor.close()
        finally:
            local.close()
            if own:
                self.rollback()


def schema_spec(pg):
    global _spec
    with _spec_lock:
        if _spec is None:
            _spec = metadata(pg, "research")[0]
        return _spec


_spec = None
_spec_lock = threading.Lock()


def translate(error):
    if isinstance(error,psycopg.IntegrityError):
        raise sqlite3.IntegrityError(error.diag.message_primary) from error
    if isinstance(error,psycopg.errors.LockNotAvailable):
        mapped = sqlite3.OperationalError("database is locked")
        mapped.sqlite_errorcode = sqlite3.SQLITE_BUSY
    else:
        mapped = sqlite3.OperationalError("PostgreSQL: "+(error.diag.message_primary or "connection unavailable"))
        mapped.sqlite_errorcode = sqlite3.SQLITE_ERROR
    raise mapped from error
