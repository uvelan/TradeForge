"""EV4 on disposable hosted PG16 only. Two real sessions, no threads or background workers."""

import os
from pathlib import Path
from time import monotonic, sleep, time_ns
from uuid import uuid4

from psycopg import ClientCursor, generators, pq, sql

from tradeforge import review_journal as journal
from tradeforge.storage_profiles import check_instance


def _denied(conn, profile, request, exception=PermissionError):
    try:
        journal.append(conn, profile, **request)
    except exception:
        return
    raise AssertionError("Unexpected review permission or lost update")


def _submit(conn, profile, request):
    return conn.execute(journal._SUBMIT, journal._parameters(profile, **request)).fetchone()[0]


def _race(admin, profile, left, right, winner, loser):
    """Send the second query now, confirm it waits on the first, then release the first commit."""
    with ClientCursor(right) as cursor:
        query = cursor.mogrify(journal._SUBMIT, journal._parameters(profile, **loser))
    with right.transaction():
        right.execute("SET LOCAL statement_timeout='12s'")
        with left.transaction():
            assert _submit(left, profile, winner) == 1
            right.pgconn.send_query(query.encode("utf8"))
            right.wait(generators.send(right.pgconn))
            deadline = monotonic() + 5
            while monotonic() < deadline:
                if admin.execute(
                    "SELECT %s = ANY(pg_catalog.pg_blocking_pids(%s))", (left.info.backend_pid, right.info.backend_pid)
                ).fetchone() == (True,):
                    break
                sleep(0.01)
            else:
                raise AssertionError("No concurrent case lock observed")
            assert admin.execute("SELECT count(*) FROM tf_evidence.review_entry").fetchone() == (0,)
        (result,) = right.wait(generators.fetch_many(right.pgconn))
        assert result.status == pq.ExecStatus.TUPLES_OK and result.get_value(0, 0) == b"-1"


def _principal(admin, role, actor, scope, expiry):
    name = "review_fixture_" + uuid4().hex
    principal = sql.Identifier(name)
    admin.execute(sql.SQL("CREATE ROLE {} NOLOGIN INHERIT").format(principal))
    admin.execute(sql.SQL("GRANT {} TO {}").format(role, principal))
    admin.execute(
        """INSERT INTO tf_evidence.review_grant
        (principal,actor,scope,generation,rights,expires_ms,enabled)
        SELECT oid,%s,%s,1,1,%s,true FROM pg_catalog.pg_roles WHERE rolname=%s""",
        (actor, scope, expiry, name),
    )
    return sql.SQL("SET SESSION AUTHORIZATION {}").format(principal)


def _panel(page):
    """Use the published cut to provision a synthetic assessment for the hosted review."""
    from research_backend.app.contracts_v2 import Case, CaseKey, Evidence
    from research_backend.app.evidence_reader_v2 import Grant, Publication
    from research_backend.app.review_v2 import Intent, bindings

    snap = page.snapshot.model_copy(update={"principal": "alice"})
    facts = Evidence(snapshot=snap, claims=page.claims, coverage=page.coverage)
    key = CaseKey(case_id="sample", portfolio="synthetic", version=3, review_version=0)
    case = Case(
        **key.model_dump(),
        **facts.model_dump(),
        committed=snap.position,
        available_ms=snap.scope.cutoff_ms,
        decision="wait",
        changed=(),
        missing=("coverage",),
        reasons=("partial",),
    )
    grant = Grant(
        snapshot=snap,
        reconciled=True,
        enabled=True,
        operations=("case",),
        current_sources=("fixture",),
        historical_sources=("fixture",),
        cases=(key,),
    )
    cut = Publication(grant=grant, evidence=facts, cases=(case,))
    scope, vector = bindings(case)
    intent = Intent(
        **key.model_dump(), scope=snap.scope, snapshot_id=snap.id, vector=vector, key=uuid4(), decision="accept"
    )
    return scope, cut, intent


def exercise(conn, profile, reconnect, role, page):
    from research_backend.app.review_v2 import submit
    from scripts.research_profile_check import validate_ci_scope

    validate_ci_scope(Path(os.environ["RUNNER_TEMP"]) / "pg-test")
    check_instance(conn, profile)
    assert conn.autocommit and conn.execute(
        "SELECT generation,rights,position FROM tf_evidence.owner WHERE singleton AND mode='collect' AND NOT restored"
    ).fetchone() == (1, 1, 1)
    expiry = page.snapshot.expires_ms
    scope, cut, intent = _panel(page)
    winner = dict(
        actor="alice",
        scope=scope,
        case_id="sample",
        assessment=3,
        expected=0,
        displayed=0,
        vector=intent.vector,
        key=intent.key,
        decision="accept",
        generation=1,
        rights=1,
        position=1,
        expires_ms=expiry,
    )
    loser = dict(winner, actor="bob", decision="reject", key=uuid4())
    alice = _principal(conn, role, "alice", scope, expiry)
    bob = _principal(conn, role, "bob", scope, expiry)
    conn.execute(
        """INSERT INTO tf_evidence.review_case
        (scope,case_id,assessment,generation,rights,position,vector,expires_ms,enabled)
        VALUES (%s,'sample',3,1,1,1,%s,%s,true)""",
        (scope, winner["vector"], expiry),
    )
    # Simulate an unsealed head without modifying the fixture's real committed seal.
    with conn.transaction(force_rollback=True):
        conn.execute("DELETE FROM tf_evidence.publication_seal")
        conn.execute(alice)
        assert _submit(conn, profile, winner) == 0
    with reconnect() as left, reconnect() as right:
        left.execute(alice)
        right.execute(bob)
        for table in ("owner", "publication_seal", "observation", "review_grant", "review_case", "review_entry"):
            assert left.execute(
                "SELECT has_table_privilege(%s,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')", ("tf_evidence." + table,)
            ).fetchone() == (False,)
        with left.transaction():
            _denied(left, profile, winner)
        _denied(left, profile, loser)
        _denied(left, profile, dict(winner, scope="2" * 64))
        _denied(left, profile, dict(winner, position=2))
        _denied(left, profile, dict(winner, generation=2))
        _denied(left, profile, dict(winner, rights=2))
        _denied(left, profile, dict(winner, displayed=2), journal.ReviewConflict)
        _race(conn, profile, left, right, winner, loser)
        assert journal.append(left, profile, **dict(winner, displayed=1)) == 1
        receipt = submit(left, profile, "alice", cut, intent, lambda: time_ns() // 1_000_000)
        assert receipt.review_version == 1 and receipt.key == intent.key
        _denied(left, profile, dict(winner, decision="reject"), journal.ReviewConflict)
        _denied(right, profile, loser, journal.ReviewConflict)
        for changed in (dict(vector="b" * 64), dict(assessment=2), dict(expires_ms=expiry + 1)):
            _denied(left, profile, dict(winner, **changed), journal.ReviewConflict)
        # An old vector is not revived by supplying the latest owner position.
        conn.execute("UPDATE tf_evidence.review_case SET position=0")
        _denied(left, profile, winner, journal.ReviewConflict)
        conn.execute("UPDATE tf_evidence.review_case SET position=1, expires_ms=1")
        _denied(left, profile, winner)
        conn.execute("UPDATE tf_evidence.review_case SET expires_ms=%s", (expiry,))
        conn.execute("UPDATE tf_evidence.review_grant SET expires_ms=1 WHERE actor='alice'")
        _denied(left, profile, winner)
        conn.execute("UPDATE tf_evidence.review_grant SET expires_ms=%s, enabled=false", (expiry,))
        _denied(left, profile, winner)
        _denied(right, profile, dict(loser, expected=1, key=uuid4()))
    assert conn.execute("SELECT review_version FROM tf_evidence.review_case").fetchall() == [(1,)]
    assert conn.execute("SELECT actor,decision,review_version FROM tf_evidence.review_entry").fetchall() == [
        ("alice", "accept", 1)
    ]
    conn.execute("UPDATE tf_evidence.review_case SET enabled=false")
    print(profile.market, "concurrent review, replay, stale vector, expiry and revocation passed")
