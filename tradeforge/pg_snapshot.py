"""Lossless compatibility exports for the TradeForge backup and read-only SQL paths."""
from contextlib import closing
import json
import sqlite3


def metadata(pg, schema):
    spec, report = pg.execute("SELECT spec,report FROM control.stores WHERE name=%s",(schema,)).fetchone()
    return json.loads(spec), json.loads(report)


def projection(table):
    cols = ",".join(table["columns"])
    if table["rowid"]:
        return cols+",rowid",cols+",_tf_rowid","_tf_rowid"
    return cols,cols,",".join(table["pk"])


def copy_rows(pg, schema, db, name, table):
    src,dst,order = projection(table)
    placeholders = ",".join("?" for _ in src.split(","))
    with pg.cursor(name="export_rows") as cursor:
        cursor.execute(f"SELECT {dst} FROM {schema}.{name} ORDER BY {order}")
        db.executemany(f"INSERT INTO {name}({src}) VALUES ({placeholders})", cursor)


def export_store(pg, schema, path):
    spec, _ = metadata(pg,schema)
    if path.exists():
        raise FileExistsError(path)
    with closing(sqlite3.connect(path)) as db, db:
        for name,table in spec["tables"].items():
            db.execute(table["ddl"])
            copy_rows(pg,schema,db,name,table)
        # A store can have no sqlite_sequence row at migration and later
        # allocate IDs. Preserve the high-water mark even after deletions.
        for name, table in spec["tables"].items():
            if "AUTOINCREMENT" not in table["ddl"].upper():
                continue
            alias = table["alias"]
            seq = pg.execute("SELECT pg_get_serial_sequence(%s,%s)",(schema+"."+name,alias)).fetchone()[0]
            value = pg.execute(f"SELECT last_value - (NOT is_called)::int FROM {seq}").fetchone()[0]
            if not value:
                continue
            db.execute("DELETE FROM sqlite_sequence WHERE name=?",(name,))
            db.execute("INSERT INTO sqlite_sequence VALUES (?,?)",(name,value))
        for ddl in spec["indexes"]+spec["views"]:
            db.execute(ddl)
        for _,_,ddl in spec["triggers"]:
            db.execute(ddl)
        if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Invalid PostgreSQL export")
