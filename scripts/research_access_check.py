"""Hosted disposable role rehearsal. No service creation or production login."""

import os
from contextlib import contextmanager
from pathlib import Path
from time import time_ns
from types import SimpleNamespace
from uuid import uuid4

from psycopg import errors, sql
from starlette.authentication import AuthCredentials
from starlette.requests import Request

from research_backend.app.contracts_v2 import Refused
from research_backend.app.evidence_authority_v2 import SessionAuthority, install
from research_backend.app.evidence_reader_v2 import Grant

__all__ = ["exercise", "install"]


def exercise(conn, profile, reconnect, access, snapshot):
    from scripts.research_profile_check import denied, denied_sql, validate_ci_scope
    from tradeforge.storage_profiles import check_instance

    validate_ci_scope(Path(os.environ["RUNNER_TEMP"]) / "pg-test")
    check_instance(conn, profile)

    token = uuid4()
    grant = Grant(
        snapshot=snapshot,
        reconciled=True,
        enabled=True,
        operations=("events",),
        current_sources=("fixture",),
        historical_sources=("fixture",),
    )
    role_name = "tf_view_" + uuid4().hex
    viewer = sql.Identifier(role_name)
    conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN INHERIT").format(viewer))
    conn.execute(sql.SQL("GRANT {} TO {}").format(access, viewer))
    denied_sql(conn, viewer, "SELECT * FROM tf_evidence.access_grant")
    denied_sql(conn, viewer, "SELECT * FROM tf_evidence.publication_pages")
    conn.execute(
        """INSERT INTO tf_evidence.access_grant(principal,token,profile,cut,enabled)
        SELECT oid,%s,%s,%s::jsonb,true FROM pg_catalog.pg_roles WHERE rolname=%s""",
        (token, profile.profile, grant.model_dump_json(), role_name),
    )

    @contextmanager
    def viewer_session():
        with reconnect() as db:
            db.execute(sql.SQL("SET SESSION AUTHORIZATION {}").format(viewer))
            yield db

    @contextmanager
    def publisher():
        with reconnect() as db:
            db.execute(sql.SQL("SET ROLE {}").format(sql.Identifier("tf_publisher_" + profile.profile.hex)))
            yield db

    principal, scope = snapshot.principal, snapshot.scope
    authority = SessionAuthority(profile, viewer_session, token)
    assert SessionAuthority(profile, reconnect, token).current(principal, scope) is None
    assert authority.current("other", scope) is None
    reader = authority.reader(principal, scope, publisher, clock_ms=lambda: time_ns() // 1_000_000)
    request = Request(
        dict(
            type="http",
            auth=AuthCredentials(["evidence:read"]),
            user=SimpleNamespace(identity=principal, is_authenticated=True),
        )
    )
    assert [c.id for c in reader.read(request, snapshot, "events", None, None, 10).claims] == ["one"]
    conn.execute("UPDATE tf_evidence.access_grant SET enabled=false WHERE token=%s", (token,))
    denied_sql(conn, viewer, "UPDATE tf_evidence.access_grant SET enabled=true")
    for statement in (
        "UPDATE tf_evidence.access_grant SET enabled=true WHERE token=%s",
        "DELETE FROM tf_evidence.access_grant WHERE token=%s",
    ):
        with conn.transaction(force_rollback=True):
            denied(conn.execute, statement, (token,), error=errors.InsufficientPrivilege)
    assert authority.current(principal, scope) is None
    denied(reader.valid, request, snapshot, error=Refused)
    print(profile.market, "profile-local authenticated publication and revocation passed")
