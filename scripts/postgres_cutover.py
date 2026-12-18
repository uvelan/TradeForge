"""Offline final reconciliation and single-writer activation. Run only with API and jobs stopped."""
from contextlib import closing, ExitStack
import argparse
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from scripts.forex_backup import create
from scripts.postgres_migrate import source_spec, source_rows, digest_rows, verify
from scripts.t04_cutover_rehearsal import DATABASES
from tradeforge.pg_snapshot import metadata
from tradeforge.postgres import MARK, open_pg, vault


def compare(source, spec):
    result = {}
    for name,table in spec["tables"].items():
        result[name] = digest_rows(source_rows(source, name, table))
    return result


def reconcile(paths, recovery, activate):
    marker = vault() / "active.json"
    if marker.exists() or marker.with_suffix(".pending").exists():
        raise FileExistsError("Already enabled or interrupted cutover")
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
                if json.loads(json.dumps(source_spec(source, schema))) != spec:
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
        # Authenticate the actual runtime roles and verify their version pins first.
        for role in ("app", "reader"):
            with open_pg("research", role) as runtime:
                for schema in paths:
                    metadata(runtime, schema)
        activate_profile(paths, marker, stack.close)


def activate_profile(paths, marker, release=lambda: None):
    """Publish active.json last. A pending binding fences readers on interruption."""
    suffix = ".pre-postgres-" + uuid4().hex[:8]
    pending = marker.with_suffix(".pending")
    config = json.dumps({k: str(v) for k, v in paths.items()}, indent=2)
    if marker.exists() or pending.exists():
        raise FileExistsError("Existing or interrupted cutover")
    # These files are small and on the same volumes as their destinations.
    # Hard links keep the original bytes reachable throughout each replacement.
    saved, staged = [], []
    with pending.open("x", encoding="utf8") as f:
        f.write(config)
        f.flush()
        os.fsync(f.fileno())
    try:
        release()
        for path in paths.values():
            for side in ("-wal", "-journal"):
                journal = Path(str(path) + side)
                if journal.exists() and journal.stat().st_size:
                    raise RuntimeError("Unsealed source. Keep all writers paused.")
            old = path.with_name(path.name + suffix)
            temp = path.with_name(path.name + suffix + ".pending")
            with temp.open("xb") as handle:
                staged.append(temp)
                handle.write(MARK)
                handle.flush()
                os.fsync(handle.fileno())
            os.link(path, old)
            saved.append((path, old))
            os.replace(temp, path)
        for _, old in saved:
            old.chmod(0o444)
        if marker.exists():
            raise FileExistsError("Another cutover is active")
        pending.rename(marker)
    except BaseException:
        # Never remove the fence if recovery itself fails.
        for path, old in reversed(saved):
            if path.samefile(old):
                old.unlink()
            else:
                old.chmod(0o600)
                os.replace(old, path)
        for temp in staged:
            temp.unlink(missing_ok=True)
        pending.unlink()
        raise
    for _, old in saved:
        print("Preserved", old)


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
