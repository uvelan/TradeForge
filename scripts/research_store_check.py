"""Offline migration rehearsal on a fresh Linux or WSL cluster and temporary SQLite file."""
import os
import secrets
import sqlite3
import subprocess
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

import psycopg
from sqlalchemy.pool import NullPool

from research_backend.app import db
from research_backend.app.markets import history, research_contracts
from research_backend.app.markets import research_routes as routes
from research_backend.app.markets.contracts import Session
from scripts import postgres_migrate as migration
from tradeforge.pg_research import Research


def cluster_shell():
    if os.name == "nt":
        return ["wsl.exe", "-d", "TradeForge", "-u", "postgres", "--exec", "bash", "-c"]
    return ["bash", "-c"]


def _candidate_ports():
    return secrets.SystemRandom().sample(range(32000, 44000), 3)


@contextmanager
def temporary_cluster():
    # Credentials are piped into the WSL child. Bind exclusively to loopback on an unused port.
    password = secrets.token_urlsafe(32)
    user = 'g1_' + secrets.token_hex(6)
    ports = _candidate_ports()
    bootstrap = """
set -eu
umask 077
dir=$(mktemp -d /tmp/tfg1.XXXXXXXX)
bin=/usr/lib/postgresql/16/bin
cleanup() {
  if [ -f "$dir/data/postmaster.pid" ]; then
    "$bin/pg_ctl" -D "$dir/data" -m fast -w stop >/dev/null || return
  fi
  case "$dir" in /tmp/tfg1.????????) rm -rf -- "$dir";; esac
}
trap cleanup EXIT
read -r secret
printf '%s\\n' "$secret" > "$dir/key"
"$bin/initdb" -U "$1" --pwfile="$dir/key" -D "$dir/data" --auth=scram-sha-256 --locale=C -E UTF8 >/dev/null
# Let PostgreSQL bind the port itself. Only retry a confirmed loopback
# collision, never a timeout, a running server or an unrelated init error.
shift
for port in "$@"; do
  if "$bin/pg_ctl" -D "$dir/data" -l "$dir/log.$port" -o "-p $port -h 127.0.0.1 -k $dir" -w start >/dev/null; then
    echo "ready $port"
    read -r -t 420 done || true
    exit 0
  fi
  if [ -f "$dir/data/postmaster.pid" ] || ! grep -Fq 'could not bind IPv4 address "127.0.0.1": Address already in use' "$dir/log.$port"; then
    echo "Temporary PostgreSQL startup failed outside port selection" >&2
    exit 1
  fi
done
echo "Temporary PostgreSQL loopback ports occupied" >&2
exit 1
"""
    with subprocess.Popen([*cluster_shell(), bootstrap, "g1", user, *map(str, ports)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        process.stdin.write(password + "\n")
        process.stdin.flush()
        ready = process.stdout.readline().strip()
        if ready not in {f"ready {candidate}" for candidate in ports}:
            raise RuntimeError("Could not start temporary PostgreSQL 16")
        port = int(ready.split()[1])

        def connect(dbname='postgres'):
            conn = psycopg.connect(host="127.0.0.1", port=port, user=user, password=password, dbname=dbname,
                                   autocommit=True, connect_timeout=4, sslmode="disable")
            conn.execute("SET search_path TO research, pg_catalog")
            return conn
        try:
            for attempt in range(6):
                try:
                    with connect() as pg:
                        pg.execute("SELECT 1")
                    break
                except psycopg.OperationalError:
                    if attempt == 5:
                        raise
                    time.sleep(1)
            yield connect
        finally:
            process.stdin.write("done\n")
            process.stdin.flush()
            if process.wait(timeout=30):
                raise RuntimeError("Temporary cluster did not shut down cleanly")



def exercise():
    request = research_contracts.CoverageQuery(venue="NSE", provider="KITE_NSE", symbols=["TEST"],
                                              start="2025-01-06", end="2025-01-07")
    report = routes.coverage(request)
    assert report["counts"] == {"COMPLETE": 1, "MISSING": 1}
    saved = routes.pin_review("NSE", report["id"], 0)
    assert routes.saved_review("NSE", saved["id"]) == saved
    return report["id"], saved["id"]


def exercise_recovery():
    from research_backend.app import research_jobs
    from research_backend.app.markets import automation

    # Keep the simulated scheduler inside the disposable database. Do not claim
    # work or dispatch any providers. A missed collection window is terminal.
    day = Session(venue="NSE", day="2025-01-06", symbol="TEST")
    now = int(day.bounds[0].timestamp() * 1000) - 300_000
    spec = automation.Schedule(venue="NSE", enabled=True, research_provider="UPSTOX")
    automation.configure(spec)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        research_jobs.intent(conn, spec, "PREMARKET", now)
    research_jobs.reconcile_pending(now + 86_400_000)
    job, = routes.catalog("NSE")["jobs"]
    assert (job["action"], job["reason"]) == ("SKIP", "MISSED_WINDOW"), job
    assert not db.rows("SELECT id FROM desk_report WHERE kind='RESEARCH_LOCAL_ALERT_V2'")
    return job


def main():
    with tempfile.TemporaryDirectory() as tmp, patch.object(db, "DATABASE", Path(tmp) / "research.sqlite3"):
        with closing(sqlite3.connect(db.DATABASE)) as local:
            local.row_factory = sqlite3.Row
            db.initialize_sqlite(local)
            local.commit()
        spec = Session(venue="NSE", day="2025-01-06", symbol="TEST")
        start, end = [int(t.timestamp() * 1000) for t in spec.bounds]
        bars = [[t, 100, 101, 99, 100, 1000] for t in range(start, end, 60000)]
        history.publish(spec, "KITE_NSE", "TRADE", "M1", bars, end)
        before = exercise()
        queries = [
            "SELECT h.id,coalesce(r.blocked,0) FROM market_hours h LEFT JOIN cash_revision r USING(id) "
            "WHERE h.venue='NSE' AND h.symbol='TEST' AND h.provider='KITE_NSE' AND h.basis='TRADE' "
            "AND h.day BETWEEN '2025-01-06' AND '2025-01-07' ORDER BY h.day,h.id LIMIT 1001",
            "SELECT id,payload FROM desk_report WHERE kind='COMPANY_LINK_V1/NSE/TEST' LIMIT 513",
            "SELECT id FROM desk_fact WHERE venue='NSE' AND symbol IN ('TEST','*') AND kind IN ('NEWS','EVENT') "
            "AND known BETWEEN 1 AND 10000 AND received<=10000"
        ]
        with closing(sqlite3.connect(db.DATABASE)) as local:
            for query in queries:
                print("SQLite", [r[-1] for r in local.execute("EXPLAIN QUERY PLAN " + query)])
        after_peer_shutdown = None
        with temporary_cluster() as connect:
            if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("TF_DISPOSABLE_PG16") == "1":
                from scripts.research_profile_check import check_pair

                after_peer_shutdown = check_pair(Path(os.environ["RUNNER_TEMP"]) / "pg-test", connect)

            with connect() as pg, pg.transaction():
                pg.execute("CREATE ROLE tf_app")
                pg.execute("CREATE ROLE tf_reader")
                pg.execute("CREATE SCHEMA control")
                pg.execute("CREATE TABLE control.stores(name TEXT PRIMARY KEY, spec TEXT NOT NULL, report TEXT NOT NULL)")
                migration.import_store(pg, "research", db.DATABASE)
                # Match the normal importer's read-only access to schema metadata.
                # Legacy SQLite expressions need it to construct the local projection.
                pg.execute("GRANT USAGE ON SCHEMA control TO tf_app")
                pg.execute("GRANT SELECT ON control.stores TO tf_app")
                for query in queries:
                    print("PG16", [r[0] for r in pg.execute("EXPLAIN " + query) if "Scan" in r[0]])
            def app():
                conn = connect()
                conn.execute("SET ROLE tf_app")
                return conn
            with patch("tradeforge.pg_research.POOL", NullPool(app)), patch.object(db, "connect", lambda: Research(db.DATABASE)):
                assert exercise() == before
                recovered = exercise_recovery()
                with db.transaction() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute("INSERT INTO desk_policy VALUES(?,?)", ("g1-rollback", "{}"))
                    conn.rollback()
                assert not db.one("SELECT 1 FROM desk_policy WHERE key=?", ("g1-rollback",))
        if after_peer_shutdown is not None:
            after_peer_shutdown()
        assert exercise() == before
        assert recovered == exercise_recovery()
        print("Identical expired job on PostgreSQL and SQLite", recovered["id"])
        print("Identical SQLite, migrated PostgreSQL and reopened SQLite receipts", *before)


if __name__ == "__main__":
    main()
