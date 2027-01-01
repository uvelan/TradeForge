"""Profile-local EV4 review journal. Only an administrator can provision heads and grants.

Use a dedicated authenticated database principal per reviewer. The Python
entry point owns the commit and refuses a pre-existing transaction. No action in
this module changes an assessment, schedules work or grants execution rights.
"""

from uuid import UUID

from psycopg import errors, sql
from psycopg.pq import TransactionStatus

from .storage_profiles import Profile, check_instance


class ReviewConflict(Exception):
    """Refresh the current panel before making another explicit choice."""


_SCHEMA = """
    CREATE TABLE tf_evidence.review_grant (
        principal oid NOT NULL, actor text NOT NULL CHECK(length(actor) BETWEEN 1 AND 128),
        scope text NOT NULL CHECK(scope ~ '^[0-9a-f]{64}$'),
        generation bigint NOT NULL CHECK(generation>0),
        rights bigint NOT NULL CHECK(rights>0),
        expires_ms bigint NOT NULL CHECK(expires_ms>0),
        enabled boolean NOT NULL DEFAULT false,
        PRIMARY KEY(principal,scope), UNIQUE(actor,scope)
    );
    CREATE TABLE tf_evidence.review_case (
        scope text NOT NULL CHECK(scope ~ '^[0-9a-f]{64}$'),
        case_id text NOT NULL CHECK(length(case_id) BETWEEN 1 AND 128),
        assessment bigint NOT NULL CHECK(assessment>=0),
        generation bigint NOT NULL CHECK(generation>0),
        rights bigint NOT NULL CHECK(rights>0),
        position bigint NOT NULL CHECK(position>=0),
        vector text NOT NULL CHECK(vector ~ '^[0-9a-f]{64}$'),
        expires_ms bigint NOT NULL CHECK(expires_ms>0),
        enabled boolean NOT NULL DEFAULT false,
        review_version bigint NOT NULL DEFAULT 0 CHECK(review_version>=0),
        PRIMARY KEY(scope,case_id)
    );
    CREATE TABLE tf_evidence.review_entry (
        actor text NOT NULL, request_key uuid NOT NULL,
        scope text NOT NULL, case_id text NOT NULL, assessment bigint NOT NULL,
        review_version bigint NOT NULL CHECK(review_version>0),
        vector text NOT NULL, generation bigint NOT NULL, rights bigint NOT NULL,
        position bigint NOT NULL, expires_ms bigint NOT NULL, recorded_ms bigint NOT NULL,
        decision text NOT NULL CHECK(decision IN ('accept','reject','defer')),
        PRIMARY KEY(actor,request_key),
        UNIQUE(scope,case_id,assessment,review_version)
    );
    REVOKE ALL ON tf_evidence.review_grant,tf_evidence.review_case,tf_evidence.review_entry FROM PUBLIC;

    CREATE FUNCTION tf_evidence.submit_review(
        p_profile uuid, p_market text, p_cluster text, p_directory text,
        p_actor text, p_scope text, p_case text, p_assessment bigint, p_expected bigint,
        p_vector text, p_key uuid, p_decision text, p_generation bigint, p_rights bigint,
        p_position bigint, p_expires bigint, p_displayed bigint
    ) RETURNS bigint LANGUAGE plpgsql STRICT SECURITY DEFINER
    SET search_path=pg_catalog,pg_temp AS $fn$
    DECLARE
        grant_expiry bigint;
        head tf_evidence.review_case%ROWTYPE;
        prior tf_evidence.review_entry%ROWTYPE;
        stamp bigint;
    BEGIN
        IF current_setting('server_version_num')::int / 10000 <> 16
           OR current_setting('data_directory') <> p_directory
           OR (SELECT system_identifier::text FROM pg_control_system()) <> p_cluster
           OR p_expected<0 OR p_expected>=9223372036854775807
           OR p_decision NOT IN ('accept','reject','defer') THEN
            RETURN 0;
        END IF;

        PERFORM 1 FROM tf_evidence.owner WHERE singleton AND NOT restored AND mode='collect'
            AND profile=p_profile AND market=p_market AND generation=p_generation
            AND rights=p_rights AND position=p_position FOR SHARE;
        IF NOT FOUND THEN RETURN 0; END IF;

        PERFORM 1 FROM tf_evidence.publication_seal
            WHERE profile=p_profile AND generation=p_generation AND rights=p_rights
            AND position=p_position FOR SHARE;
        IF NOT FOUND THEN RETURN 0; END IF;

        SELECT expires_ms INTO grant_expiry FROM tf_evidence.review_grant
            WHERE principal=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=SESSION_USER)
            AND actor=p_actor AND scope=p_scope AND enabled
            AND generation=p_generation AND rights=p_rights FOR SHARE;
        IF NOT FOUND THEN RETURN 0; END IF;

        SELECT * INTO head FROM tf_evidence.review_case
            WHERE scope=p_scope AND case_id=p_case AND enabled FOR UPDATE;
        IF NOT FOUND THEN RETURN 0; END IF;

        -- Check the wall clock after waiting. Transaction time can predate revocation or expiry.
        stamp := floor(extract(epoch FROM clock_timestamp())*1000)::bigint;
        IF stamp>=least(grant_expiry,head.expires_ms,p_expires) THEN RETURN 0; END IF;
        IF (head.assessment,head.vector,head.expires_ms,head.generation,head.rights,head.position) IS DISTINCT FROM
           (p_assessment,p_vector,p_expires,p_generation,p_rights,p_position) THEN RETURN -1; END IF;

        SELECT * INTO prior FROM tf_evidence.review_entry
            WHERE actor=p_actor AND request_key=p_key;
        IF FOUND THEN
            IF (prior.scope,prior.case_id,prior.assessment,prior.review_version,prior.vector,
                prior.decision,prior.generation,prior.rights,prior.position,prior.expires_ms)
                IS DISTINCT FROM
               (p_scope,p_case,p_assessment,p_expected+1,p_vector,p_decision,
                p_generation,p_rights,p_position,p_expires) THEN RETURN -1; END IF;
            RETURN prior.review_version;
        END IF;
        IF head.review_version<>p_expected OR p_displayed<>p_expected THEN RETURN -1; END IF;

        INSERT INTO tf_evidence.review_entry
            (actor,request_key,scope,case_id,assessment,review_version,vector,generation,
             rights,position,expires_ms,recorded_ms,decision)
            VALUES (p_actor,p_key,p_scope,p_case,p_assessment,p_expected+1,p_vector,p_generation,
                    p_rights,p_position,p_expires,stamp,p_decision)
            ON CONFLICT (actor,request_key) DO NOTHING;
        IF NOT FOUND THEN RETURN -1; END IF;
        UPDATE tf_evidence.review_case SET review_version=p_expected+1
            WHERE scope=p_scope AND case_id=p_case;
        -- A unique key wait on another case may have consumed the remaining grant.
        IF floor(extract(epoch FROM clock_timestamp())*1000)::bigint >= least(grant_expiry,head.expires_ms,p_expires) THEN
            RAISE EXCEPTION 'Expired review' USING ERRCODE='42501';
        END IF;
        RETURN p_expected+1;
    END;
    $fn$;
    REVOKE ALL ON FUNCTION tf_evidence.submit_review FROM PUBLIC;
"""


def install(conn, profile: Profile):
    """Install once on an empty original profile. No reviewer or case is enabled."""
    role = sql.Identifier("tf_review_" + profile.profile.hex)
    with conn.transaction():
        check_instance(conn, profile)
        owner = conn.execute(
            "SELECT profile,market FROM tf_evidence.owner WHERE mode='quarantined' AND singleton "
            "AND NOT restored AND generation=0 AND position=0 FOR UPDATE"
        ).fetchone()
        if owner != (profile.profile, profile.market):
            raise PermissionError("Requires an empty original profile")
        conn.execute(_SCHEMA)
        conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOINHERIT").format(role))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA tf_evidence TO {}").format(role))
        conn.execute(sql.SQL("GRANT EXECUTE ON FUNCTION tf_evidence.submit_review TO {}").format(role))
    return role


_SUBMIT = "SELECT tf_evidence.submit_review(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"


def _parameters(
    profile: Profile,
    *,
    actor: str,
    scope: str,
    case_id: str,
    assessment: int,
    expected: int,
    displayed: int,
    vector: str,
    key: UUID,
    decision: str,
    generation: int,
    rights: int,
    position: int,
    expires_ms: int,
):
    if (
        not isinstance(key, UUID)
        or any(
            type(v) is not int or not 0 <= v < 2**63
            for v in (assessment, expected, displayed, generation, rights, position, expires_ms)
        )
        or any(
            type(v) is not str or not v.strip() or len(v) > 128 or not v.isprintable()
            for v in (actor, scope, case_id, vector)
        )
        or type(decision) is not str
        or decision not in ("accept", "reject", "defer")
    ):
        raise ValueError("Invalid review intent")
    return (
        profile.profile,
        profile.market,
        profile.cluster,
        str(profile.data),
        actor,
        scope,
        case_id,
        assessment,
        expected,
        vector,
        key,
        decision,
        generation,
        rights,
        position,
        expires_ms,
        displayed,
    )


def append(conn, profile: Profile, **request) -> int:
    """Return the committed review version or the same permitted receipt on replay."""
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise PermissionError("A fresh autocommit connection is required")
    params = _parameters(profile, **request)
    with conn.transaction():
        try:
            (version,) = conn.execute(_SUBMIT, params).fetchone()
        except errors.InsufficientPrivilege:
            raise PermissionError("Review not permitted") from None
        if version == -1:
            raise ReviewConflict("Review changed. Refresh before continuing.")
        if not version or version < 0:
            raise PermissionError("Review not permitted")
        return version
