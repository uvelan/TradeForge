"""Isolated PG16 rehearsal, called only by the GitHub-hosted backend job."""

import os
import re
import sys
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql

from scripts import research_review_check
from tradeforge import recovery_witness, review_journal
from tradeforge import storage_profiles as store


def validate_ci_scope(socket: Path):
    if (
        not __debug__
        or sys.platform != "linux"
        or os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("TF_DISPOSABLE_PG16") != "1"
        or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
        or os.environ.get("RUNNER_OS") != "Linux"
        or not os.environ.get("RUNNER_TEMP")
        or not socket.is_absolute()
        or socket != Path(os.environ["RUNNER_TEMP"]) / "pg-test"
        or socket.resolve(strict=True) != socket
        or socket.stat().st_uid != os.getuid()
        or not (socket / ".s.PGSQL.5432").is_socket()
    ):
        raise RuntimeError("Requires the isolated hosted PostgreSQL fixture")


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


def bind_writer(conn, generation):
    # Fixture-only grants. The storage library has no operation that activates a writer.
    result = conn.execute(
        "UPDATE tf_evidence.owner SET rights=1,generation=%s,"
        + BIND_SESSION
        + " WHERE mode='quarantined' AND NOT restored AND generation=%s",
        (generation, 0 if generation == 1 else generation),
    )
    if result.rowcount != 1:
        raise PermissionError("Fixture generation was already consumed")


def as_writer(conn, profile, generation, item):
    with conn.transaction():
        role = sql.Identifier("tf_intake_" + profile.profile.hex)
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
        return store.capture(conn, profile, generation, item)


def denied_sql(conn, role, query):
    with conn.transaction(force_rollback=True):
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
        denied(conn.execute, query, error=psycopg.errors.InsufficientPrivilege)


def rehearse_restore(profile, reconnect, frozen, target_name, item):
    # Obtain the witness independently on the original database, outside the recovery copy.
    with reconnect() as original, original.transaction():
        generation, position, rights = original.execute(
            "SELECT generation,position,rights FROM tf_evidence.owner"
            " WHERE mode='quarantined' AND NOT restored FOR SHARE"
        ).fetchone()
        verified = store.export_rows(original, profile)
        witness = store.Checkpoint(
            profile.market, profile.profile, generation, position, rights, 1, store.receipt_digest(verified)
        )

    with reconnect(dbname=target_name) as target:
        store.install(target, profile)
        order = store.RecoveryOrder(witness, frozenset(), 1)

        def authority(market, key):
            assert (market, key) == (profile.market, profile.profile)
            return order

        def restore(snapshot):
            tail = {k: [] for k in store.TABLES}
            return store.restore_fenced(target, profile, snapshot, tail, authority)

        denied(restore, {**frozen, "position": 2}, error=ValueError)
        denied(restore, {**frozen, "profile": str(uuid4())}, error=ValueError)
        restore(frozen)
        restored = store.export_rows(target, profile)
        checkpoint = store.Checkpoint(
            profile.market, profile.profile, 2, restored["position"], 1, 1, store.receipt_digest(restored)
        )
        proof = dict(snapshot=restored, purge_verified=True, tail_reconciled=True, fenced=True)
        assert store.recovery_state(checkpoint, witness, **proof) == "review_required"
        for missing in (
            None,
            replace(witness, position=2),
            replace(witness, rights=2),
            replace(witness, stop_revision=2),
        ):
            assert store.recovery_state(checkpoint, missing, **proof) == "quarantined"
        denied(store.capture, target, profile, 1, item)
        denied(store.install_writer, target, profile)
        denied(bind_writer, target, 1)
        denied(restore, frozen, error=ValueError)
        assert not target.execute("SELECT * FROM tf_evidence.publication_seal").fetchall()
        denied(
            target.execute,
            "UPDATE tf_evidence.owner SET mode='read_only'",
            error=psycopg.errors.CheckViolation,
        )
        denied_sql(
            target, sql.Identifier("tf_coverage_" + profile.profile.hex), "SELECT * FROM tf_evidence.observation"
        )
        denied_sql(target, sql.Identifier("tf_intake_" + profile.profile.hex), "SELECT * FROM tf_evidence.outbox")
        assert target.execute("SELECT mode,generation FROM tf_evidence.owner").fetchone() == ("quarantined", 0)


def _news_fixture():
    return {
        "format": "news.v1",
        "notices": [
            dict(
                subject="SYNTH",
                origin="issuer",
                id="one",
                version="v1",
                supersedes=None,
                status="original",
                title="Synthetic notice",
                citation="test",
                published_ms=12,
                available_ms=21,
                clock_domain="UTC",
                precision_ms=1,
                uncertainty_ms=0,
            )
        ],
    }


def _publication(profile, reconnect, venue, cutoff_ms, position=1, generation=1):
    from research_backend.app.contracts_v2 import Epochs, Scope, Snapshot
    from research_backend.app.evidence_publication_v2 import committed_reader
    from research_backend.app.evidence_reader_v2 import Grant

    scope = Scope(venue=venue, subject="SYNTH", horizon="session" if venue == "FX" else "swing", cutoff_ms=cutoff_ms)
    snapshot = Snapshot(
        scope=scope,
        profile=str(profile.profile),
        principal="fixture",
        id="sample",
        position=position,
        epochs=Epochs(**(dict.fromkeys(Epochs.model_fields, 1) | {"owner": generation})),
        expires_ms=cutoff_ms + 60_000,
    )
    grant = Grant(
        snapshot=snapshot,
        enabled=True,
        reconciled=True,
        operations=("events",),
        historical_sources=("fixture",),
        current_sources=("fixture",),
    )

    @contextmanager
    def publisher():
        with reconnect() as conn:
            conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier("tf_publisher_" + profile.profile.hex)))
            yield conn

    reader = committed_reader(
        profile, publisher, grant, lambda _: "fixture", lambda *_: grant, clock_ms=lambda: time.time_ns() // 1_000_000
    )
    result = reader.read(None, snapshot, "events", None, None, 10)
    assert [c.id for c in result.claims] == ["one"] and result.coverage[0].state == "partial"
    return reader, snapshot


def exercise(conn, profile, reconnect):
    store.install(conn, profile)
    wrong = replace(profile, cluster="1" if profile.cluster != "1" else "2")
    denied(store.install_reader, conn, wrong, error=ValueError)
    reader = store.install_reader(conn, profile)
    writer = store.install_writer(conn, profile)
    publisher = store.install_publisher(conn, profile)
    from scripts import research_access_check

    access = research_access_check.install(conn, profile)
    reviewer = review_journal.install(conn, profile)
    denied_sql(conn, reader, "SELECT * FROM tf_evidence.publication_pages")
    denied_sql(conn, writer, "SELECT * FROM tf_evidence.publication_pages")
    denied_sql(conn, writer, "SELECT * FROM tf_evidence.publication_head")
    denied_sql(conn, reader, "SELECT * FROM tf_evidence.publisher_instance()")
    denied_sql(conn, reader, "SELECT tf_evidence.publication_valid('NSE',ARRAY['test'],1)")
    venue = "NSE" if profile.market == "INDIA" else "FX"
    item = store.Receipt(uuid4(), "fixture", venue, 20, _news_fixture(), 5, 18, 1, 2, 1)
    denied(as_writer, conn, profile, 1, item)
    bind_writer(conn, 1)
    for query in (
        "SELECT * FROM tf_evidence.observation",
        "UPDATE tf_evidence.publication_seal SET sealed_ms=1",
        "UPDATE tf_evidence.owner SET generation=9",
        "DELETE FROM tf_evidence.coverage_page",
        "UPDATE tf_evidence.outbox SET invalidated=false",
        "INSERT INTO tf_evidence.observation DEFAULT VALUES",
    ):
        denied_sql(conn, writer, query)
        denied_sql(conn, publisher, query)
    denied_sql(conn, reader, "SELECT * FROM tf_evidence.observation")
    denied(as_writer, conn, wrong, 1, item, error=ValueError)
    denied(store.fence, conn, wrong, 1, error=ValueError)
    assert as_writer(conn, profile, 1, item) == 1
    assert as_writer(conn, profile, 1, item) == 1
    mutated = _news_fixture()
    mutated["notices"][0]["precision_ms"] = True
    denied(as_writer, conn, profile, 1, replace(item, payload=mutated), error=ValueError)
    denied(as_writer, conn, profile, 1, replace(item, rights_epoch=2))
    assert conn.execute("SELECT sealed_ms FROM tf_evidence.publication_head").fetchone() == (None,)
    assert not conn.execute("SELECT * FROM tf_evidence.publication_pages").fetchall()
    with reconnect() as observer:
        denied(store.seal_committed, observer, profile, 1, 1)
    denied(store.seal_committed, conn, profile, 1, 0)
    cutoff = store.seal_committed(conn, profile, 1, 1)
    assert cutoff == store.seal_committed(conn, profile, 1, 1)
    denied(_publication, profile, reconnect, venue, cutoff - 1)
    with conn.transaction():
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(reader))
        assert conn.execute("SELECT page,expected FROM tf_evidence.current_pages").fetchall() == [(1, 2)]
    published, snapshot = _publication(profile, reconnect, venue, cutoff)
    research_access_check.exercise(conn, profile, reconnect, access, snapshot)
    evidence = published.read(None, snapshot, "events", None, None, 10)
    research_review_check.exercise(conn, profile, reconnect, reviewer, evidence)
    from research_backend.app.research_agent.ledger import PostgresStore

    ledger = PostgresStore(conn, profile)
    ledger.install()
    denied_sql(conn, reader, "SELECT * FROM tf_evidence.investigation")
    denied_sql(conn, writer, "SELECT * FROM tf_evidence.investigation")
    with ledger.transaction("synthetic") as row:
        row.update(calls=3, reads=6, outbox="synthetic")
    with reconnect() as resumed:
        with PostgresStore(resumed, profile).transaction("synthetic") as row:
            assert row["calls"] == 3 and row["reads"] == 6
            assert row["owner"] == [1, 1, 1, str(profile.profile), profile.market == "FX"]
    print(profile.market, "durable offline case budget survived reconnection")

    with reconnect() as observer, conn.transaction(force_rollback=True):
        assert published.valid(None, snapshot)
        assert as_writer(conn, profile, 1, replace(item, delivery=uuid4(), page=2)) == 2
        denied(store.seal_committed, conn, profile, 1, 2)
        # Releasing the intake savepoint preserves its SET LOCAL ROLE until
        # the outer rollback. Inspect the unsealed view as the publisher.
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(publisher))
        assert conn.execute("SELECT sealed_ms FROM tf_evidence.publication_head").fetchone() == (None,)
        # Plain MVCC reads cannot observe the allocated but uncommitted watermark or its page.
        assert observer.execute("SELECT position FROM tf_evidence.owner").fetchone() == (1,)
        assert observer.execute("SELECT page FROM tf_evidence.current_pages").fetchall() == [(1,)]
        assert published.valid(None, snapshot)
    assert store.export_rows(conn, profile)["position"] == 1
    inspect_case = "SELECT state FROM tf_evidence.investigation WHERE id='synthetic'"
    assert conn.execute(inspect_case).fetchone()[0]["outbox"] == "synthetic"
    assert store.fence(conn, profile, 1) == 2
    invalidated = conn.execute(inspect_case).fetchone()[0]
    assert "outbox" not in invalidated and invalidated["invalid"] and invalidated["correction"] == "synthetic"
    print(profile.market, "investigation invalidated on the same owner transition")
    denied(published.valid, None, snapshot)
    print(profile.market, "committed news publication, visibility and fencing passed")
    denied(as_writer, conn, profile, 1, item)
    denied(store.fence, conn, profile, 1)
    assert not conn.execute("SELECT * FROM tf_evidence.current_pages").fetchall()
    frozen = store.export_rows(conn, profile)
    name = "restore_" + uuid4().hex
    conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
    rehearse_restore(profile, reconnect, frozen, name, item)
    with reconnect() as successor:
        bind_writer(successor, 2)
        denied(bind_writer, conn, 2)
        denied(as_writer, conn, profile, 1, item)
        denied(store.fence, conn, profile, 2)
        denied(as_writer, conn, profile, 2, replace(item, delivery=uuid4(), page=2))
        assert as_writer(successor, profile, 2, replace(item, delivery=uuid4(), page=2)) == 2
        assert not successor.execute("SELECT * FROM tf_evidence.publication_pages").fetchall()
        next_cutoff = store.seal_committed(successor, profile, 2, 2)
        # A new writer cannot silently republish an invalidated generation.
        denied(_publication, profile, reconnect, venue, next_cutoff, 2, 2)
        assert conn.execute("SELECT position FROM tf_evidence.publication_pages").fetchall() == [(2,)]
        assert store.fence(successor, profile, 2) == 3
        assert not conn.execute("SELECT * FROM tf_evidence.publication_pages").fetchall()
    return store.export_rows(conn, profile)


def after_shutdown(peer, profile, reconnect, previous):
    if peer.data.exists():
        raise AssertionError("Peer fixture still present")
    with reconnect() as check:
        assert store.receipt_digest(store.export_rows(check, profile)) == store.receipt_digest(previous)
        bind_writer(check, 3)
        venue = "BSE" if profile.market == "INDIA" else "FX"
        separate = _news_fixture()
        separate["notices"][0].update(id="two", title="Unrelated notice", available_ms=31)
        item = store.Receipt(uuid4(), "fixture", venue, 30, separate, 20, 28, 1, 1, 1)
        assert as_writer(check, profile, 3, item) == 3
        assert store.fence(check, profile, 3) == 4
        saved = store.export_rows(check, profile)
        assert saved["position"] == 3
        return saved


def check_pair(socket: Path, connect):
    validate_ci_scope(socket)
    from scripts.research_store_check import temporary_cluster

    def primary(dbname="postgres"):
        return psycopg.connect(host=str(socket), dbname=dbname, autocommit=True, connect_timeout=5)

    def bind(conn, market, *, primary_fixture=False):
        cluster, data = conn.execute(
            "SELECT system_identifier::text,current_setting('data_directory') FROM pg_control_system()"
        ).fetchone()
        path = Path(data).resolve(strict=True)
        if primary_fixture:
            if path != socket:
                raise RuntimeError("Expected CI socket fixture")
        elif not re.fullmatch(r"/tmp/tfg1\.[A-Za-z0-9]{8}/data", str(path)) or path.stat().st_uid != os.getuid():
            raise RuntimeError("Expected generated research fixture")
        # Keep the synthetic recovery media outside the cluster removed by temporary_cluster.
        return store.Profile(market, uuid4(), cluster, path, socket.parent / ("copy-" + uuid4().hex))

    def capture_boundary(profile, reconnect, image):
        directory = Path.cwd() / "evidence" / ("recovery-" + profile.market)
        directory.mkdir(parents=True, mode=0o700)
        with reconnect() as observer:
            # Simulated withdrawal from the live source, independent of the saved bytes.
            (delivery,) = observer.execute("SELECT delivery FROM tf_evidence.observation WHERE position=1").fetchone()
            pin = recovery_witness.capture(
                observer,
                profile,
                directory,
                position=1,
                removed=frozenset({delivery}),
                stop_revision=1,
                retention_revision=1,
            )
        base, tail = recovery_witness.split(image, 1)
        profile.backup.mkdir(mode=0o700)
        for name, value in (("base.json", base), ("tail.json", tail)):
            with (profile.backup / name).open("xb") as out:
                out.write(store.canonical(value).encode())
                out.flush()
                os.fsync(out.fileno())
        print(profile.market, "independent synthetic receipt SHA256", pin.digest)
        return pin

    def recover_lost(pin):
        profile = pin.source
        assert not profile.data.exists()
        # Consume and retire the only staged plaintext copy. No raw data goes into evidence/.
        base_path, tail_path = profile.backup / "base.json", profile.backup / "tail.json"
        frozen, suffix = base_path.read_bytes(), tail_path.read_bytes()
        base_path.unlink()
        tail_path.unlink()
        profile.backup.rmdir()
        assert not profile.backup.exists()
        order = pin.authority(profile.market, profile.profile)
        older, tail = pin.verify(frozen, suffix)
        assert older["position"] == 1 < order.checkpoint.position
        expected = store.receipt_digest(store.reconcile_copy(older, tail, order))
        with temporary_cluster() as replacement, replacement() as db:
            target = replace(bind(db, profile.market), profile=profile.profile)
            assert target.cluster != profile.cluster
            store.disjoint(profile.data, profile.backup, target.data, target.backup)
            store.install(db, target)
            denied(recovery_witness.restore, db, target, pin, frozen, b"{}", error=ValueError)
            denied(store.restore_fenced, db, target, older, {}, pin.authority, error=ValueError)
            changed = iter([order, replace(order, retention_revision=2)])
            denied(store.restore_fenced, db, target, older, tail, lambda *_: next(changed))
            assert store.export_rows(db, target)["position"] == 0
            digest = recovery_witness.restore(db, target, pin, frozen, suffix)
            denied(recovery_witness.restore, db, target, pin, frozen, suffix, error=ValueError)
            del frozen, suffix, older, tail
            restored = store.export_rows(db, target)
            assert digest == expected == store.receipt_digest(restored)
            assert restored["position"] == order.checkpoint.position
            for row in restored["tables"]["observation"]:
                # Delivery 2 replays the same origin and item in a later generation.
                if row["position"] in (1, 2):
                    assert row["payload"] == {"removed": True}
                else:
                    assert row["position"] == 3 and row["payload"]["notices"][0]["id"] == "two"
            denied(store.install_writer, db, target)
            denied(bind_writer, db, 1)
            denied(bind_writer, db, order.checkpoint.generation)
            assert db.execute("SELECT mode,restored FROM tf_evidence.owner").fetchone() == ("quarantined", True)
        print(profile.market, "replacement cluster verified after peer loss, restore stays quarantined")

    # Use another disposable India fixture for the reverse direction. Never stop
    # the shared socket cluster, which is needed by the later integration suite.
    with temporary_cluster() as india_peer:
        with india_peer() as peer, connect() as fx:
            temporary = bind(peer, "INDIA")
            other = bind(fx, "FX")
            store.validate_pair(temporary, other)
            india_pin = capture_boundary(temporary, india_peer, exercise(peer, temporary, india_peer))
            right = exercise(fx, other, connect)
    fx_pin = capture_boundary(other, connect, after_shutdown(temporary, other, connect, right))
    del right
    recover_lost(india_pin)
    with primary() as india:
        first = bind(india, "INDIA", primary_fixture=True)
        store.validate_pair(first, other)
        left = exercise(india, first, primary)

    def after_peer_shutdown():
        after_shutdown(other, first, primary, left)
        recover_lost(fx_pin)
        print("PG16 restricted writer, fencing, quarantined restores and both peer-stop directions passed")

    return after_peer_shutdown
