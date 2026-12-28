"""Rehearsable migration of the three local stores. Never write to source SQLite stores."""
from contextlib import closing
from hashlib import sha256
import argparse
import json
from pathlib import Path
import re
import sqlite3

from tradeforge.postgres import open_pg, settings, VERSION
from tradeforge.pg_snapshot import metadata, projection


def ident(name):
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", name):
        raise ValueError("Unexpected identifier")
    return name


def sqlite_meta(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Damaged source")
    spec = dict(tables={}, indexes=[], triggers=[], views=[], fk=[], sequences=[])
    for kind, name, table, ddl in db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY rowid"):
        ident(name)
        if name == "sqlite_sequence":
            spec["sequences"] = db.execute("SELECT * FROM sqlite_sequence").fetchall()
        elif kind == "table":
            cols = db.execute(f"PRAGMA table_info({name})").fetchall()
            pk = [c[1] for c in sorted(cols, key=lambda c:c[5]) if c[5]]
            alias = next((c[1] for c in cols if pk == [c[1]] and c[2]=="INTEGER"), None)
            spec["tables"][name] = dict(ddl=ddl, columns=[ident(c[1]) for c in cols],
                                        rowid="WITHOUT ROWID" not in ddl.upper() and not alias, alias=alias, pk=pk)
            keys = {}
            for key, _, target, src, dst, upd, delete, _ in db.execute(f"PRAGMA foreign_key_list({name})"):
                item = keys.setdefault(key, dict(table=name,target=ident(target),src=[],dst=[],upd=upd,delete=delete))
                item["src"].append(ident(src))
                if dst:
                    item["dst"].append(ident(dst))
            spec["fk"].extend(keys.values())
        elif kind == "trigger":
            spec["triggers"].append((name,table,ddl))
        elif kind == "index":
            spec["indexes"].append(ddl)
        elif kind == "view":
            spec["views"].append(ddl)
    return spec


EMPTY_ON_LEGACY_IMPORT = ("partition_publications_v1", "ai_review_submissions")


def source_spec(db, schema):
    """Validate the research schema without writing to a sealed source."""
    spec = sqlite_meta(db)
    if schema != "research":
        return spec
    from research_backend.app.db import initialize_sqlite
    from tradeforge.publication import _install_registry
    with closing(sqlite3.connect(":memory:")) as model:
        model.row_factory = sqlite3.Row
        initialize_sqlite(model)
        _install_registry(model)
        model.row_factory = None
        expected = sqlite_meta(model)
    # An older backup has no submission history. Never synthesize missing
    # protections for an existing table or reconstruct historical uploads.
    for name in EMPTY_ON_LEGACY_IMPORT:
        if name not in spec["tables"]:
            spec["tables"][name] = expected["tables"][name]
            spec["triggers"].extend(t for t in expected["triggers"] if t[1] == name)
            spec["indexes"].extend(i for i in expected["indexes"] if f" ON {name}(" in i)
            spec["fk"].extend(k for k in expected["fk"] if k["table"] == name)

    def signature(meta):
        # SQLite may quote a table name when a legacy upgrade renames it.
        def normalize(ddl):
            ddl = re.sub(r'^CREATE TABLE "(\w+)"', r'CREATE TABLE \1', ddl)
            return " ".join(ddl.split())
        return sorted(map(normalize, [
            *(t["ddl"] for t in meta["tables"].values()), *meta["indexes"],
            *meta["views"], *(t[2] for t in meta["triggers"]),
        ]))
    if signature(spec) != signature(expected):
        raise ValueError("Research schema or evidence protections differ from this version")
    return spec


def source_rows(db, name, table):
    if name in EMPTY_ON_LEGACY_IMPORT and not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone():
        return ()
    src, _, order = projection(table)
    return db.execute(f"SELECT {src} FROM {name} ORDER BY {order.replace('_tf_rowid','rowid')}")


def convert(ddl):
    ddl = re.sub(r"\bINTEGER\b", "BIGINT", ddl, flags=re.I)
    ddl = re.sub(r"\bREAL\b", "DOUBLE PRECISION", ddl, flags=re.I)
    ddl = re.sub(r"\bBLOB\b", "BYTEA", ddl, flags=re.I)
    ddl = re.sub(r"\s+REFERENCES\s+\w+\s*(?:\([^()]*\))?(?:\s+ON DELETE (?:SET NULL|CASCADE|RESTRICT))?", "", ddl, flags=re.I)
    ddl = re.sub(r",\s*FOREIGN KEY\s*\([^()]*\)\s*(?=,|\))", "", ddl, flags=re.I)
    ddl = ddl.replace("WITHOUT ROWID","").replace("AUTOINCREMENT","")
    return ddl.replace("strftime('%Y-%m-%dT%H:%M:%fZ','now')",
                       """to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')""")


def create_tables(pg, spec):
    pg.execute("""CREATE FUNCTION json_valid(text) RETURNS boolean LANGUAGE sql IMMUTABLE
                  AS $$ SELECT $1 IS NULL OR $1 IS JSON $$""")
    pg.execute("""CREATE FUNCTION json_extract(text,text) RETURNS text LANGUAGE sql IMMUTABLE STRICT
                  AS $$ SELECT $1::json #>> string_to_array(substr($2,3),'.') $$""")
    for name, table in spec["tables"].items():
        ddl = convert(table["ddl"]).strip()
        if table["rowid"]:
            ddl = ddl[:-1] + ", _tf_rowid BIGINT GENERATED BY DEFAULT AS IDENTITY UNIQUE)"
        if col := table["alias"]:
            ddl = re.sub(rf"\b{col}\s+BIGINT\s+PRIMARY KEY", f"{col} BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY", ddl, flags=re.I)
        try:
            pg.execute(ddl)
        except Exception:
            print("Invalid schema", name, ddl[:720])
            raise


def constraints(pg, spec):
    for ddl in spec["indexes"]:
        pg.execute(ddl)
    for key in spec["fk"]:
        dst = "(" + ",".join(key["dst"]) + ")" if key["dst"] else ""
        pg.execute(f"""ALTER TABLE {key['table']} ADD FOREIGN KEY ({','.join(key['src'])})
            REFERENCES {key['target']}{dst} ON DELETE {key['delete']} ON UPDATE {key['upd']}""")
    for ddl in spec["views"]:
        pg.execute(ddl)
    pg.execute("""CREATE FUNCTION reject_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
                  BEGIN RAISE EXCEPTION '%', TG_ARGV[0] USING ERRCODE='23514'; END $$""")
    for name, table, ddl in spec["triggers"]:
        m = re.search(r"BEFORE (UPDATE|DELETE) ON .+?RAISE\(\s*ABORT,\s*'([^']+)'", ddl, re.S|re.I)
        if m:
            pg.execute(f"CREATE TRIGGER {name} BEFORE {m[1]} ON {table} FOR EACH ROW EXECUTE FUNCTION reject_mutation('{m[2]}')")
        elif name in ("notify_paper_event","notify_recording_event"):
            body = ddl[ddl.index("INSERT INTO"):ddl.rindex(";")]
            pg.execute(f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN {body}; RETURN NEW; END $$")
            condition = "WHEN (NEW.kind IN ('HALT','CLOSE','REJECT'))" if name == "notify_paper_event" else ""
            pg.execute(f"CREATE TRIGGER {name} AFTER INSERT ON {table} FOR EACH ROW {condition} EXECUTE FUNCTION {name}()")
        else:
            raise ValueError("Unmapped trigger: "+name)


def digest_rows(rows, writer=None):
    digest = sha256()
    count = 0
    for row in rows:
        if writer:
            writer.write_row(row)
        for value in row:
            raw = value if isinstance(value,bytes) else str(value).encode()
            digest.update(type(value).__name__.encode()+len(raw).to_bytes(8,"big")+raw)
        count += 1
    return [count,digest.hexdigest()]


def import_store(pg, schema, file):
    pg.execute(f"CREATE SCHEMA {schema}")
    pg.execute(f"SET LOCAL search_path = {schema}, pg_catalog")
    with closing(sqlite3.connect(file.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("BEGIN")
        spec = source_spec(db, schema)
        create_tables(pg,spec)
        report = {}
        for name, table in spec["tables"].items():
            _, dst, _ = projection(table)
            with pg.cursor().copy(f"COPY {name} ({dst}) FROM STDIN") as writer:
                report[name] = digest_rows(source_rows(db, name, table), writer)
            sequence = "_tf_rowid" if table["rowid"] else table["alias"]
            if sequence:
                high = dict(spec["sequences"]).get(name,0)
                pg.execute(f"""SELECT setval(pg_get_serial_sequence('{name}','{sequence}'),
                    greatest(coalesce(max({sequence}),0),%s,0)+1,false) FROM {name}""",(high,))
        constraints(pg,spec)
        pg.execute("INSERT INTO control.stores VALUES(%s,%s,%s)", (schema,json.dumps(spec),json.dumps(report)))
        pg.execute(f"GRANT USAGE ON SCHEMA {schema} TO tf_app,tf_reader")
        pg.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO tf_reader,tf_app")
        pg.execute(f"GRANT INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {schema} TO tf_app")
        pg.execute(f"GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {schema} TO tf_app")
        pg.execute(f"GRANT SELECT ON ALL SEQUENCES IN SCHEMA {schema} TO tf_reader")
        if schema=="catalog":
            pg.execute("REVOKE INSERT,UPDATE,DELETE ON alembic_version FROM tf_app")
            pg.execute("REVOKE UPDATE,DELETE ON dataset_versions FROM tf_app")
        verify(pg,schema)


def verify(pg,schema):
    spec, report = metadata(pg,schema)
    for name, table in spec["tables"].items():
        _,dst,order = projection(table)
        with pg.cursor(name="verify_rows") as cursor:
            cursor.execute(f"SELECT {dst} FROM {schema}.{name} ORDER BY {order}")
            actual = digest_rows(cursor)
        if actual != report[name]:
            raise ValueError(f"Mismatch {schema}.{name}: {actual} vs {report[name]}")
    print(schema, len(report), "tables", sum(r[0] for r in report.values()),"rows",
          len(spec["triggers"]),"triggers",len(spec["indexes"]),"indexes",len(spec["fk"]),"keys",flush=True)


def migrate(profile, cache):
    with open_pg("control","migration") as pg, pg.transaction():
        pg.execute("CREATE SCHEMA control")
        pg.execute("CREATE TABLE control.identity(instance TEXT PRIMARY KEY,version INTEGER NOT NULL)")
        pg.execute("INSERT INTO control.identity VALUES(%s,%s)",(settings("migration")["instance"],VERSION))
        pg.execute("CREATE TABLE control.stores(name TEXT PRIMARY KEY, spec TEXT NOT NULL, report TEXT NOT NULL)")
        pg.execute("GRANT USAGE ON SCHEMA control TO tf_reader, tf_app")
        pg.execute("GRANT SELECT ON ALL TABLES IN SCHEMA control TO tf_reader, tf_app")
        for schema, file in (("cache",cache),("catalog",profile/"database/trading.sqlite3"),
                             ("research",profile/"research/tradeforge.sqlite3")):
            import_store(pg,schema,file)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("profile",type=Path)
    parser.add_argument("cache",type=Path)
    args=parser.parse_args()
    migrate(args.profile,args.cache)
