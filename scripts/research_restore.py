"""Disposable research-store recovery test tools. Never open a configured operator database."""

from contextlib import contextmanager
import subprocess
from unittest.mock import patch

import psycopg
from sqlalchemy.pool import NullPool

from research_backend.app import db
from scripts import postgres_migrate as migration
from scripts.research_store_check import temporary_cluster
from tradeforge.pg_research import Research


@contextmanager
def rehearsal(sqlite_path):
    """Load the scratch SQLite snapshot, export it, interrupt import, then restore to a new database.

    Caller supplies only the temporary test fixture. No dump path, database host, credentials,
    existing server or restore destination can be specified. All bytes remain local.
    """
    with temporary_cluster() as connect:
        with connect() as source:
            port = source.info.port
            user = source.info.user
            password = source.pgconn.password
            if not user.startswith("g1_") or source.info.host != "127.0.0.1" or not password:
                raise RuntimeError("Expected an isolated recovery cluster")
            with source.transaction():
                source.execute("CREATE ROLE tf_app")
                source.execute("CREATE ROLE tf_reader")
                source.execute("CREATE SCHEMA control")
                source.execute("CREATE TABLE control.stores(name TEXT PRIMARY KEY, spec TEXT NOT NULL, report TEXT NOT NULL)")
                migration.import_store(source, "research", sqlite_path)
            source.execute("CREATE DATABASE restored TEMPLATE template0")

        def restored():
            pg = psycopg.connect(host="127.0.0.1", port=port, user=user, password=password.decode(),
                                 dbname="restored", autocommit=True, connect_timeout=4, sslmode="disable")
            pg.execute("SET search_path TO research, pg_catalog")
            return pg

        def tool(name, database, options, payload=b""):
            # Do not expose the ephemeral cluster password in the process list or logs.
            launch = 'set -eu; IFS= read -r PGPASSWORD; export PGPASSWORD; exec "$@"'
            command = ["wsl.exe", "-d", "TradeForge", "-u", "postgres", "--exec", "bash", "-c", launch,
                       "recovery", "/usr/lib/postgresql/16/bin/" + name, "-h", "127.0.0.1", "-p", str(port),
                       "-U", user, "--no-password", "-d", database, *options]
            return subprocess.run(command, input=password + b"\n" + payload, capture_output=True, timeout=75)

        export = tool("pg_dump", "postgres", ["--format=custom"])
        if export.returncode or not export.stdout.startswith(b"PGDMP"):
            raise RuntimeError("Disposable research export did not complete")
        archive = export.stdout
        flags = ["--single-transaction", "--exit-on-error"]
        interrupted = tool("pg_restore", "restored", flags, archive[:len(archive) // 2])
        with restored() as pg:
            if not interrupted.returncode or pg.execute("SELECT to_regnamespace('research')").fetchone()[0]:
                raise RuntimeError("Incomplete import did not roll back")
        result = tool("pg_restore", "restored", flags, archive)
        if result.returncode:
            raise RuntimeError("Disposable restore failed: " + result.stderr.decode(errors="replace")[-600:])

        def app():
            pg = restored()
            pg.execute("SET ROLE tf_app")
            return pg

        with patch("tradeforge.pg_research.POOL", NullPool(app)), patch.object(db, "connect", lambda: Research(sqlite_path)):
            yield len(archive)
