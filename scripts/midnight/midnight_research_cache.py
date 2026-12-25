"""Disposable SQLite cache for verified research data. Never stores executable objects."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import NamedTemporaryFile
import zlib

import numpy as np
import pyarrow as pa

from scripts.midnight_learning import canonical


def atomic_write(path, payload):
    """Readers see the complete previous or complete next result."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        name = Path(temp.name)
        try:
            temp.write(canonical(payload).encode())
            temp.flush()
            os.fsync(temp.fileno())
        except BaseException:
            temp.close()
            name.unlink(missing_ok=True)
            raise
    try:
        os.replace(name, path)
    finally:
        name.unlink(missing_ok=True)


def revision(registration):
    """The monitor registration pins the existing studies. Pin the audit separately."""
    scripts = Path(__file__).resolve().parent
    app = scripts.parents[1] / "research_backend/app"
    files = [Path(__file__), scripts / "midnight_rejection_audit.py", scripts / "midnight_liquidity.py",
             app / "midnight_rejection_learning.py", app / "midnight_liquidity.py"]
    pins = [registration, sys.version, np.__version__, pa.__version__]
    return sha256(canonical(pins).encode() + b"".join(sha256(p.read_bytes()).digest() for p in files)).hexdigest()


class AuditCache:
    """Single machine, disposable derived values. Source checks remain mandatory."""

    def __init__(self, folder, version):
        self.version = version
        self.hits = self.misses = 0
        self.path = Path(folder) / "midnight-cache.sqlite3" if folder else None
        from tradeforge.postgres import active
        self.postgres = bool(self.path and active(self.path, "cache"))
        if self.path and not self.postgres:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(self.connect()) as db:
                db.execute("""CREATE TABLE IF NOT EXISTS entries(
                    id TEXT PRIMARY KEY, digest TEXT NOT NULL, payload BLOB NOT NULL)""")

    def connect(self):
        if self.postgres:
            from tradeforge.postgres import open_pg
            return open_pg("cache")
        return sqlite3.connect(self.path, timeout=30)

    def key(self, *args):
        return sha256(canonical([self.version, *args]).encode()).hexdigest()

    def get(self, key):
        if self.path:
            with closing(self.connect()) as db:
                marker = "%s" if self.postgres else "?"
                row = db.execute("SELECT digest, payload FROM entries WHERE id="+marker, (key,)).fetchone()
            if row and sha256(key.encode() + row[1]).hexdigest() == row[0]:
                self.hits += 1
                return json.loads(zlib.decompress(row[1]))
        self.misses += 1
        return None

    def put(self, key, value):
        if not self.path:
            return
        payload = zlib.compress(canonical(value).encode(), level=1)
        checksum = sha256(key.encode() + payload).hexdigest()
        with closing(self.connect()) as db, db:
            query = ("""INSERT INTO entries(id,digest,payload) VALUES (%s,%s,%s)
                        ON CONFLICT(id) DO UPDATE SET digest=excluded.digest,payload=excluded.payload"""
                     if self.postgres else "INSERT OR REPLACE INTO entries VALUES (?,?,?)")
            db.execute(query, (key, checksum, payload))
