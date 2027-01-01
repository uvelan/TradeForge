"""Server-side authority for one authenticated, profile-local publication session.

No public grant writer or login provisioning. The operator binds a database
principal to a cut. Revocation, expiry or a changed cut invalidates the reader.
"""

from uuid import UUID

from psycopg import sql
from psycopg.pq import TransactionStatus

from tradeforge.storage_profiles import Profile, check_instance

from .contracts_v2 import Scope
from .evidence_publication_v2 import committed_reader
from .evidence_reader_v2 import Grant


def install(conn, profile: Profile):
    """Empty original only. The role can check only its own session's grants."""
    role = sql.Identifier("tf_access_" + profile.profile.hex)
    with conn.transaction():
        check_instance(conn, profile)
        if conn.execute(
            "SELECT profile,market FROM tf_evidence.owner WHERE singleton AND mode='quarantined'"
            " AND NOT restored AND generation=0 AND position=0 FOR UPDATE"
        ).fetchone() != (profile.profile, profile.market):
            raise PermissionError("Expected empty profile")
        conn.execute("""
            CREATE TABLE tf_evidence.access_grant(
                principal oid NOT NULL,
                token uuid PRIMARY KEY,
                profile uuid NOT NULL REFERENCES tf_evidence.owner(profile),
                cut jsonb NOT NULL CHECK(jsonb_typeof(cut)='object'),
                enabled boolean NOT NULL DEFAULT false
            );
            REVOKE ALL ON tf_evidence.access_grant FROM PUBLIC;
            CREATE FUNCTION tf_evidence.revoke_only() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,pg_temp AS $guard$
            BEGIN
                IF TG_OP='UPDATE' AND OLD.enabled AND NOT NEW.enabled
                   AND (to_jsonb(OLD)-'enabled')=(to_jsonb(NEW)-'enabled') THEN RETURN NEW; END IF;
                RAISE EXCEPTION 'Only grant revocation is allowed' USING ERRCODE='42501';
            END;
            $guard$;
            REVOKE ALL ON FUNCTION tf_evidence.revoke_only() FROM PUBLIC;
            CREATE TRIGGER no_reuse BEFORE UPDATE OR DELETE ON tf_evidence.access_grant
                FOR EACH ROW EXECUTE FUNCTION tf_evidence.revoke_only();
            CREATE FUNCTION tf_evidence.session_cut(k uuid, instance text, directory text)
            RETURNS jsonb LANGUAGE sql VOLATILE STRICT SECURITY DEFINER
            SET search_path=pg_catalog,pg_temp AS $body$
              SELECT a.cut FROM tf_evidence.access_grant a
              JOIN pg_catalog.pg_roles r ON r.oid=a.principal
              JOIN tf_evidence.publication_head h USING(profile)
              WHERE a.token=k AND a.enabled AND r.rolname=SESSION_USER
                AND (SELECT system_identifier::text FROM pg_catalog.pg_control_system())=instance
                AND current_setting('data_directory')=directory
                AND current_setting('server_version_num')::int/10000=16
                AND h.generation=(a.cut#>>'{snapshot,epochs,owner}')::bigint
                AND h.rights=(a.cut#>>'{snapshot,epochs,rights}')::bigint
                AND h.position=(a.cut#>>'{snapshot,position}')::bigint
                AND h.sealed_ms <= (a.cut#>>'{snapshot,scope,cutoff_ms}')::bigint
                AND (a.cut#>>'{snapshot,expires_ms}')::bigint > extract(epoch FROM clock_timestamp()) * 1000
            $body$;
            REVOKE ALL ON FUNCTION tf_evidence.session_cut(uuid,text,text) FROM PUBLIC;
        """)
        conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOINHERIT").format(role))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA tf_evidence TO {}").format(role))
        conn.execute(sql.SQL("GRANT EXECUTE ON FUNCTION tf_evidence.session_cut(uuid,text,text) TO {}").format(role))
    return role


class SessionAuthority:
    """A trusted server supplies the connection factory. No request field selects a role or token."""

    def __init__(self, profile: Profile, connect, token: UUID):
        if not isinstance(token, UUID):
            raise ValueError("Expected local grant identifier")
        self._connect = connect
        self._token = token
        self._profile = profile

    def current(self, actor: str, scope: Scope):
        with self._connect() as conn:
            if conn.info.transaction_status != TransactionStatus.IDLE:
                raise PermissionError("Fresh grant check required")
            with conn.transaction():
                conn.execute("SET TRANSACTION READ ONLY")
                row = conn.execute(
                    "SELECT tf_evidence.session_cut(%s,%s,%s)::text",
                    (self._token, self._profile.cluster, str(self._profile.data)),
                ).fetchone()
        if not row or row[0] is None:
            return None
        grant = Grant.model_validate_json(row[0])
        snap = grant.snapshot
        if (
            not grant.reconciled
            or not grant.enabled
            or snap.principal != actor
            or scope != snap.scope
            or snap.profile != str(self._profile.profile)
            or (scope.venue == "FX") != (self._profile.market == "FX")
        ):
            return None
        return grant

    def reader(self, actor, scope, publisher, *, clock_ms):
        grant = self.current(actor, scope)
        if grant is None:
            raise PermissionError("No current publication permission")
        return committed_reader(self._profile, publisher, grant, authenticated_actor, self.current, clock_ms=clock_ms)


def authenticated_actor(request):
    """Use only the server authentication middleware's identity, never forwarded headers."""
    user = request.scope.get("user")
    auth = request.scope.get("auth")
    if user is None or auth is None or user.is_authenticated is not True or "evidence:read" not in auth.scopes:
        return None
    return user.identity
