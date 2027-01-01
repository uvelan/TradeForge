"""Additional offline proof inside the existing two PostgreSQL 16 CI fixtures only."""

from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql

from tradeforge import storage_profiles as store


def denied(function, *args, error=PermissionError):
    try:
        function(*args)
    except error:
        return
    raise AssertionError("Unexpected permission, stale write or conflicting replay")


BIND_SESSION = (
    "writer_pid=pg_backend_pid(), writer_start=(SELECT backend_start FROM pg_catalog.pg_stat_activity "
    "WHERE pid=pg_backend_pid()), mode='collect'"
)


def exercise(conn, profile, reconnect):
    store.install(conn, profile)
    wrong = replace(profile, cluster="1" if profile.cluster != "1" else "2")
    denied(store.install_reader, conn, wrong, error=ValueError)
    reader = store.install_reader(conn, profile)
    venue = "NSE" if profile.market == "INDIA" else "FX"
    item = store.Receipt(uuid4(), "fixture", venue, 20, {"value": True}, 5, 18, 1, 2, 1)
    denied(store.capture, conn, profile, 1, item)

    # Only these two empty CI schemas are ever placed into synthetic collection mode.
    conn.execute("UPDATE tf_evidence.owner SET generation=1, rights=1, " + BIND_SESSION)
    denied(store.capture, conn, wrong, 1, item, error=ValueError)
    denied(store.fence, conn, wrong, 1, error=ValueError)
    assert store.capture(conn, profile, 1, item) == 1
    assert store.capture(conn, profile, 1, item) == 1
    denied(store.capture, conn, profile, 1, replace(item, payload={"value": 1}), error=ValueError)
    denied(store.capture, conn, profile, 1, replace(item, rights_epoch=0))
    with conn.transaction():
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(reader))
        assert conn.execute("SELECT page,expected FROM tf_evidence.current_pages").fetchall() == [(1, 2)]
        with conn.transaction(force_rollback=True):
            denied(conn.execute, "SELECT * FROM tf_evidence.observation", error=psycopg.errors.InsufficientPrivilege)
    with conn.transaction(force_rollback=True):
        assert store.capture(conn, profile, 1, replace(item, delivery=uuid4(), page=2)) == 2
    assert store.export_rows(conn, profile)["position"] == 1
    assert store.fence(conn, profile, 1) == 2
    denied(store.capture, conn, profile, 1, item)
    denied(store.fence, conn, profile, 1)
    assert not conn.execute("SELECT * FROM tf_evidence.current_pages").fetchall()
    frozen = store.export_rows(conn, profile)
    # Restore a logical backup into a separate empty database owned only by this CI instance.
    name = "restore_" + uuid4().hex
    conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
    with reconnect(dbname=name) as target:
        store.install(target, profile)
        denied(store.restore_rows, target, profile, {**frozen, "position": 2}, error=ValueError)
        store.restore_rows(target, profile, frozen)
        assert store.receipt_digest(frozen) == store.receipt_digest(store.export_rows(target, profile))
        denied(store.capture, target, profile, 1, item)
        assert target.execute("SELECT mode,generation FROM tf_evidence.owner").fetchone() == ("quarantined", 0)
    # Simulate a reviewed successor in the original database, never in the recovered copy.
    with reconnect() as successor:
        assert (
            successor.execute(
                "UPDATE tf_evidence.owner SET " + BIND_SESSION + " WHERE mode='quarantined' AND generation=2"
            ).rowcount
            == 1
        )
        denied(store.capture, conn, profile, 1, item)
        denied(store.fence, conn, profile, 2)
        denied(store.capture, conn, profile, 2, replace(item, delivery=uuid4(), page=2))
        assert store.capture(successor, profile, 2, replace(item, delivery=uuid4(), page=2)) == 2
        assert store.fence(successor, profile, 2) == 3
    return store.export_rows(conn, profile)


def check_pair(socket: Path, connect):
    # Connections are owned by the existing checks.yml backend job. Never start a server here.
    def primary(dbname="postgres"):
        return psycopg.connect(host=str(socket), dbname=dbname, autocommit=True, connect_timeout=5)

    def bind(conn, market):
        cluster, data = conn.execute(
            "SELECT system_identifier::text,current_setting('data_directory') FROM pg_control_system()"
        ).fetchone()
        path = Path(data).resolve(strict=True)
        if market == "INDIA" and path != socket.resolve(strict=True):
            raise RuntimeError("Expected CI socket fixture")
        if market == "FX" and not str(path).startswith("/tmp/tfg1."):
            raise RuntimeError("Expected generated research fixture")
        return store.Profile(market, uuid4(), cluster, path, path.parent / ("backup-" + market))

    with primary() as india, connect() as fx:
        first, other = bind(india, "INDIA"), bind(fx, "FX")
        store.validate_pair(first, other)
        left = exercise(india, first, primary)
        right = exercise(fx, other, connect)
        assert left["market"] != right["market"]

    def after_peer_shutdown():
        if other.data.exists():
            raise AssertionError("Peer fixture still present")
        with primary() as check:
            assert store.export_rows(check, first) == left
            check.execute("UPDATE tf_evidence.owner SET " + BIND_SESSION + " WHERE generation=3")
            item = store.Receipt(uuid4(), "fixture", "BSE", 30, {}, 20, 28, 1, 1, 1)
            assert store.capture(check, first, 3, item) == 3
            assert store.fence(check, first, 3) == 4
        print("PG16 instance IDs, page receipts, role checks, fencing, handoff and isolated restores passed")

    return after_peer_shutdown
