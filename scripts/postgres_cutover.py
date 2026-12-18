"""Offline final reconciliation and single-writer activation. Run only with API and jobs stopped."""
from contextlib import closing, ExitStack
import argparse
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from scripts.forex_backup import create
from scripts.postgres_migrate import sqlite_meta, digest_rows, verify
from scripts.t04_cutover_rehearsal import DATABASES
from tradeforge.pg_snapshot import metadata, projection
from tradeforge.postgres import MARK, open_pg, vault


def compare(source, spec):
    result = {}
    for name,table in spec["tables"].items():
        src,_,order = projection(table)
        order = order.replace("_tf_rowid","rowid")
        result[name] = digest_rows(source.execute(f"SELECT {src} FROM {name} ORDER BY {order}"))
    return result


def reconcile(paths, recovery, activate):
    marker = vault() / "active.json"
    if marker.exists():
        raise FileExistsError("Already enabled")
    for path in paths.values():
        if not path.is_file() or path.is_symlink():
            raise ValueError("Missing or linked source")
    with ExitStack() as stack:
        conns = {}
        for name, path in paths.items():
            db = stack.enter_context(closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True)))
            if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                raise RuntimeError("Active database reader")
            db.execute("BEGIN IMMEDIATE")
            conns[name] = db
        from research_backend.app.ops_backup import busy
        db = conns["research"]
        if (busy(db) or db.execute("SELECT 1 FROM market_capture WHERE state='RUNNING'").fetchone()
            or db.execute("SELECT 1 FROM arrival_leases").fetchone()
            or db.execute("SELECT 1 FROM ops_backups WHERE status='RUNNING'").fetchone()):
            raise RuntimeError("Drain jobs first")
        if activate:
            profile = create(paths["catalog"].parent.parent, recovery)
            with closing(sqlite3.connect(paths["cache"].as_uri()+"?mode=ro",uri=True)) as src:
                # The portable backup is sealed. Keep the cache alongside it.
                cache_copy = recovery / (profile.name + "-midnight-cache.sqlite3")
                if cache_copy.exists():
                    raise FileExistsError(cache_copy)
                with closing(sqlite3.connect(cache_copy)) as target:
                    src.backup(target)
                    if target.execute("PRAGMA integrity_check").fetchone()!=("ok",):
                        raise RuntimeError("Cache backup failed")
            print("Final backup",profile,flush=True)
        with open_pg("control","migration") as pg,pg.transaction():
            for schema, source in conns.items():
                spec, baseline = metadata(pg, schema)
                if json.loads(json.dumps(sqlite_meta(source))) != spec:
                    raise ValueError("Schema or sequence changed: "+schema)
                current = compare(source,spec)
                if current != baseline:
                    if schema != "cache":
                        raise ValueError("Source advanced. Repeat staging from fresh backup: "+schema)
                    # Only the disposable cache can be regenerated between rehearsals.
                    verify(pg,"cache")
                    pg.execute("DELETE FROM cache.entries")
                    with pg.cursor().copy("COPY cache.entries(id,digest,payload,_tf_rowid) FROM STDIN") as writer:
                        for row in source.execute("SELECT id,digest,payload,rowid FROM entries"):
                            writer.write_row(row)
                    pg.execute("""SELECT setval(pg_get_serial_sequence('cache.entries','_tf_rowid'),
                        coalesce(max(_tf_rowid),0)+1,false) FROM cache.entries""")
                    pg.execute("UPDATE control.stores SET report=%s WHERE name='cache'",(json.dumps(current),))
                verify(pg,schema)
        if not activate:
            return
        # Bind every store at once. Never create a second writable SQLite store
        # if credentials or the service become unavailable.
        staged = marker.with_suffix(".pending")
        staged.write_text(json.dumps({k:str(v) for k,v in paths.items()},indent=2))
        if marker.exists():
            raise RuntimeError("Another cutover is active")
        staged.rename(marker)
    suffix = ".pre-postgres-" + uuid4().hex[:8]
    for path in paths.values():
        if any(Path(str(path)+side).exists() and Path(str(path)+side).stat().st_size
               for side in ("-wal","-journal")):
            raise RuntimeError("Unsealed source. Keep all writers paused.")
        old = path.with_name(path.name+suffix)
        # Original remains on its source volume. A non-SQLite marker at the
        # previous filename stops unconverted tools from writing stale data.
        pending = path.with_name(path.name+".pending")
        with pending.open("xb") as handle:
            handle.write(MARK)
        path.rename(old)
        try:
            os.replace(pending,path)
        except BaseException:
            old.rename(path)
            raise
        old.chmod(0o444)
        print("Preserved",old)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",type=Path)
    parser.add_argument("cache",type=Path)
    parser.add_argument("recovery",type=Path)
    parser.add_argument("--activate",action="store_true")
    args=parser.parse_args()
    paths = {"catalog":args.profile.resolve()/DATABASES[0],"research":args.profile.resolve()/DATABASES[1],
             "cache":args.cache.resolve()}
    reconcile(paths,args.recovery.resolve(),args.activate)
