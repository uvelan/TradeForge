"""Local evidence store primitives. No implicit connection, activation or trading grants."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import UUID

from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

Market = Literal["INDIA", "FX"]


@dataclass(frozen=True)
class Profile:
    market: Market
    profile: UUID
    cluster: str
    data: Path
    backup: Path

    def __post_init__(self):
        if self.market not in ("INDIA", "FX") or not isinstance(self.profile, UUID):
            raise ValueError("Invalid identity")
        if (
            not isinstance(self.cluster, str)
            or not self.cluster.isdecimal()
            or not self.cluster.isascii()
            or self.cluster.startswith("0")
        ):
            raise ValueError("Missing PostgreSQL system identifier")
        for path in (self.data, self.backup):
            if not path.is_absolute() or path.resolve() != path:
                raise ValueError("Use canonical absolute storage paths")
        disjoint(self.data, self.backup)


def disjoint(*roots: Path):
    for i, path in enumerate(roots):
        for other in roots[:i]:
            if path.is_relative_to(other) or other.is_relative_to(path):
                raise ValueError("Overlapping storage scopes")


def validate_pair(left: Profile, right: Profile):
    """Provisioning-only check. Neither runtime needs access to the peer."""
    if left.market == right.market or left.profile == right.profile or left.cluster == right.cluster:
        raise ValueError("Shared market, profile or PostgreSQL instance")
    disjoint(left.data, left.backup, right.data, right.backup)


@dataclass(frozen=True)
class Checkpoint:
    market: Market
    profile: UUID
    generation: int
    position: int
    rights: int
    stop_revision: int
    receipt_digest: str

    def __post_init__(self):
        if self.market not in ("INDIA", "FX") or not isinstance(self.profile, UUID):
            raise ValueError("Invalid checkpoint scope")
        for n in (self.generation, self.position, self.rights, self.stop_revision):
            if type(n) is not int or n < 0:
                raise ValueError("Invalid recovery boundary")
        if (
            not isinstance(self.receipt_digest, str)
            or len(self.receipt_digest) != 64
            or any(c not in "0123456789abcdef" for c in self.receipt_digest)
        ):
            raise ValueError("Missing receipt digest")


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def receipt_digest(snapshot):
    return hashlib.sha256(canonical(snapshot).encode()).hexdigest()


def recovery_state(
    restored: Checkpoint,
    witness: Checkpoint | None,
    *,
    snapshot: dict,
    purge_verified: bool,
    tail_reconciled: bool,
    fenced: bool,
) -> Literal["quarantined", "review_required"]:
    """Advisory comparison only. Neither result grants any database access."""
    if (
        not isinstance(restored, Checkpoint)
        or not isinstance(witness, Checkpoint)
        or restored is witness
        or restored != witness
        or type(snapshot) is not dict
        or snapshot.get("position") != restored.position
        or snapshot.get("market") != restored.market
        or snapshot.get("profile") != str(restored.profile)
        or not all(x is True for x in (purge_verified, tail_reconciled, fenced))
    ):
        return "quarantined"
    try:
        if restored.receipt_digest != receipt_digest(snapshot):
            return "quarantined"
        validate_snapshot(snapshot, restored.market)
        if any(
            not r["invalidated"] or r["generation"] >= restored.generation or r["rights_epoch"] != restored.rights
            for r in snapshot["tables"]["outbox"]
        ):
            return "quarantined"
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        return "quarantined"
    return "review_required"


@dataclass(frozen=True)
class Receipt:
    delivery: UUID
    source: str
    venue: str
    observed_ms: int
    payload: dict
    interval_start: int
    interval_end: int
    rights_epoch: int
    expected_pages: int
    page: int

    def __post_init__(self):
        if not isinstance(self.delivery, UUID) or not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("Invalid source identity")
        if type(self.payload) is not dict or not self.source.isprintable() or len(self.source) > 128:
            raise ValueError("Invalid observation")
        payload_copy(self.payload)
        if self.venue not in ("NSE", "BSE", "FX"):
            raise ValueError("Wrong venue")
        if any(type(n) is not int or n < 0 for n in (self.interval_start, self.interval_end, self.rights_epoch)):
            raise ValueError("Invalid interval")
        if self.rights_epoch == 0:
            raise ValueError("Missing rights epoch")
        if type(self.observed_ms) is not int or self.observed_ms < 0:
            raise ValueError("Missing receipt clock")
        if not self.interval_start < self.interval_end <= self.observed_ms:
            raise ValueError("Invalid interval end")
        if (
            type(self.page) is not int
            or type(self.expected_pages) is not int
            or not (1 <= self.page <= self.expected_pages)
        ):
            raise ValueError("Invalid page boundary")


def payload_copy(payload):
    """Evidence uses exact integer units or decimal strings. Never round through JSONB floats."""

    def valid(value):
        if type(value) is list:
            return all(valid(v) for v in value)
        if type(value) is dict:
            return all(type(k) is str and valid(k) and valid(v) for k, v in value.items())
        if type(value) is str:
            return "\0" not in value
        return value is None or type(value) in (bool, int)

    if type(payload) is not dict or not valid(payload):
        raise ValueError("Invalid JSON receipt")
    return json.loads(canonical(payload).encode())


def check_instance(conn, profile: Profile):
    cluster, version, directory = conn.execute(
        "SELECT system_identifier::text, current_setting('server_version_num')::int, "
        "current_setting('data_directory') FROM pg_catalog.pg_control_system()"
    ).fetchone()
    if cluster != profile.cluster or version // 10000 != 16 or Path(directory).resolve() != profile.data:
        raise ValueError("Wrong PostgreSQL instance")


def install(conn, profile: Profile):
    """Explicit one-time migration on an empty, dedicated cluster. Start quarantined."""
    with conn.transaction():
        check_instance(conn, profile)
        conn.execute("""
            CREATE SCHEMA tf_evidence;
            REVOKE ALL ON SCHEMA tf_evidence FROM PUBLIC;
            CREATE TABLE tf_evidence.owner (
                singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                profile uuid UNIQUE NOT NULL,
                market text NOT NULL CHECK (market IN ('INDIA','FX')),
                generation bigint NOT NULL DEFAULT 0 CHECK (generation >= 0),
                position bigint NOT NULL DEFAULT 0 CHECK (position >= 0),
                rights bigint NOT NULL DEFAULT 0 CHECK (rights >= 0),
                restored boolean NOT NULL DEFAULT false,
                CHECK (NOT restored OR (mode='quarantined' AND generation=0 AND rights=0)),
                writer_pid integer,
                writer_start timestamptz,
                CHECK ((writer_pid IS NOT NULL AND writer_start IS NOT NULL AND mode='collect'
                        AND rights>0 AND generation>0)
                    OR (writer_pid IS NULL AND writer_start IS NULL AND mode <> 'collect')),
                mode text NOT NULL DEFAULT 'quarantined'
                    CHECK (mode IN ('quarantined','read_only','collect'))
            );
            CREATE TABLE tf_evidence.observation (
                delivery uuid PRIMARY KEY,
                position bigint NOT NULL UNIQUE,
                source text NOT NULL CHECK (length(btrim(source)) BETWEEN 1 AND 128),
                venue text NOT NULL CHECK (venue IN ('NSE','BSE','FX')),
                observed_ms bigint NOT NULL CHECK (observed_ms >= 0),
                interval_start bigint NOT NULL CHECK (interval_start >= 0),
                interval_end bigint NOT NULL CHECK (interval_start < interval_end AND interval_end <= observed_ms),
                rights_epoch bigint NOT NULL CHECK (rights_epoch > 0),
                payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object')
            );
            CREATE TABLE tf_evidence.publication_seal (
                profile uuid PRIMARY KEY REFERENCES tf_evidence.owner(profile),
                generation bigint NOT NULL CHECK (generation > 0),
                rights bigint NOT NULL CHECK (rights > 0),
                position bigint NOT NULL CHECK (position >= 0),
                sealed_ms bigint NOT NULL CHECK (sealed_ms > 0)
            );
            CREATE TABLE tf_evidence.coverage_page (
                delivery uuid PRIMARY KEY REFERENCES tf_evidence.observation,
                page integer NOT NULL CHECK (page > 0),
                expected integer NOT NULL CHECK (expected >= page)
            );
            CREATE TABLE tf_evidence.outbox (
                delivery uuid PRIMARY KEY REFERENCES tf_evidence.observation,
                generation bigint NOT NULL CHECK (generation > 0),
                rights_epoch bigint NOT NULL CHECK (rights_epoch > 0),
                processed_ms bigint CHECK (processed_ms >= 0),
                invalidated boolean NOT NULL DEFAULT false
            );
        """)
        conn.execute(_CAPTURE_SQL)
        conn.execute("INSERT INTO tf_evidence.owner (profile,market) VALUES (%s,%s)", (profile.profile, profile.market))


_WRITER = (
    " AND writer_pid=pg_catalog.pg_backend_pid() AND writer_start="
    " (SELECT backend_start FROM pg_catalog.pg_stat_activity WHERE pid=pg_catalog.pg_backend_pid())"
)


# Only this append operation is available to the non-login intake role.
# Return negative sentinels for errors so the caller rolls back its transaction.
_CAPTURE_SQL = (
    """
    CREATE FUNCTION tf_evidence.capture_page(
        p_profile uuid, p_market text, p_cluster text, p_data text, p_generation bigint,
        p_delivery uuid, p_source text, p_venue text, p_observed bigint, p_payload jsonb,
        p_start bigint, p_end bigint, p_rights bigint, p_page integer, p_expected integer
    ) RETURNS bigint LANGUAGE plpgsql STRICT SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp AS $body$
    DECLARE
        head bigint;
        prior_position bigint;
        same_page boolean;
    BEGIN
        IF current_setting('server_version_num')::int / 10000 <> 16
           OR current_setting('data_directory') <> p_data
           OR (SELECT system_identifier::text FROM pg_control_system()) <> p_cluster THEN
            RETURN -2;
        END IF;
        SELECT position INTO head FROM tf_evidence.owner
        WHERE profile=p_profile AND market=p_market AND mode='collect'
            AND generation=p_generation AND rights=p_rights
            AND p_generation>0 AND p_rights>0
            AND ((market='FX' AND p_venue='FX') OR (market='INDIA' AND p_venue IN ('NSE','BSE')))
        """
    + _WRITER
    + """
        FOR UPDATE;
        IF NOT FOUND THEN RETURN 0; END IF;
        IF p_source !~ '[^[:space:]]' OR p_source ~ '[[:cntrl:]]'
            OR length(p_source)>128 OR jsonb_typeof(p_payload)<>'object'
            OR EXISTS (
                SELECT 1 FROM jsonb_path_query(p_payload, 'strict $.** ? (@.type() == "number")') AS n(val)
                WHERE scale(val::numeric) <> 0
            ) THEN
            RETURN -3;
        END IF;
        SELECT o.position,
               (o.source,o.venue,o.observed_ms,o.payload,o.interval_start,o.interval_end,o.rights_epoch,p.page,p.expected)
               = (p_source,p_venue,p_observed,p_payload,p_start,p_end,p_rights,p_page,p_expected)
        INTO prior_position, same_page FROM tf_evidence.observation o
        JOIN tf_evidence.coverage_page p USING (delivery) WHERE o.delivery=p_delivery;
        IF FOUND THEN
            IF same_page THEN RETURN prior_position; END IF;
            RETURN -1;
        END IF;
        head := head + 1;
        INSERT INTO tf_evidence.observation
            (delivery,position,source,venue,observed_ms,payload,interval_start,interval_end,rights_epoch)
            VALUES (p_delivery,head,p_source,p_venue,p_observed,p_payload,p_start,p_end,p_rights);
        INSERT INTO tf_evidence.coverage_page (delivery,page,expected) VALUES (p_delivery,p_page,p_expected);
        INSERT INTO tf_evidence.outbox (delivery,generation,rights_epoch) VALUES (p_delivery,p_generation,p_rights);
        UPDATE tf_evidence.owner SET position=head WHERE singleton;
        RETURN head;
    END;
    $body$;
    REVOKE ALL ON FUNCTION tf_evidence.capture_page FROM PUBLIC;
"""
)


def install_writer(conn, profile: Profile):
    """Grant only the checked intake function. Assignment and fencing remain administrative."""
    role = sql.Identifier("tf_intake_" + profile.profile.hex)
    with conn.transaction():
        check_instance(conn, profile)
        owner = conn.execute(
            "SELECT profile,market FROM tf_evidence.owner WHERE mode='quarantined'"
            " AND NOT restored AND generation=0 AND position=0 FOR UPDATE"
        ).fetchone()
        if owner != (profile.profile, profile.market):
            raise PermissionError("Requires an empty original profile")
        conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOINHERIT").format(role))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA tf_evidence TO {}").format(role))
        conn.execute(sql.SQL("GRANT EXECUTE ON FUNCTION tf_evidence.capture_page TO {}").format(role))
    return role


def capture(conn, profile: Profile, generation: int, receipt: Receipt) -> int:
    """Atomic idempotent page receipt. Never treat a page as a complete interval."""
    if type(generation) is not int or generation <= 0:
        raise ValueError("Invalid writer generation")
    if receipt.venue not in (("FX",) if profile.market == "FX" else ("NSE", "BSE")):
        raise ValueError("Wrong venue")
    with conn.transaction():
        (position,) = conn.execute(
            "SELECT tf_evidence.capture_page(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                profile.profile,
                profile.market,
                profile.cluster,
                str(profile.data),
                generation,
                receipt.delivery,
                receipt.source,
                receipt.venue,
                receipt.observed_ms,
                Jsonb(payload_copy(receipt.payload)),
                receipt.interval_start,
                receipt.interval_end,
                receipt.rights_epoch,
                receipt.page,
                receipt.expected_pages,
            ),
        ).fetchone()
        if position == -2:
            raise ValueError("Wrong PostgreSQL instance")
        if position == -1:
            raise ValueError("Conflicting delivery")
        if position == -3:
            raise ValueError("Invalid observation")
        if position is None or position <= 0:
            raise PermissionError("Unavailable or stale owner")
        return position


COLUMNS = {
    "observation": frozenset(
        (
            "delivery",
            "position",
            "source",
            "venue",
            "observed_ms",
            "payload",
            "interval_start",
            "interval_end",
            "rights_epoch",
        )
    ),
    "coverage_page": frozenset(("delivery", "page", "expected")),
    "outbox": frozenset(("delivery", "generation", "rights_epoch", "processed_ms", "invalidated")),
}
TABLES = tuple(COLUMNS)


def export_rows(conn, profile: Profile):
    """Restricted recovery copy. Never export grants, ownership or enablement."""
    with conn.transaction():
        check_instance(conn, profile)
        owner = conn.execute(
            "SELECT profile,market,position FROM tf_evidence.owner WHERE singleton FOR SHARE"
        ).fetchone()
        if not owner or owner[:2] != (profile.profile, profile.market):
            raise ValueError("Missing owner")
        rows = {}
        for name in TABLES:
            query = sql.SQL("SELECT to_jsonb(t) FROM tf_evidence.{} t ORDER BY delivery").format(sql.Identifier(name))
            rows[name] = [row[0] for row in conn.execute(query)]
        return {"profile": str(owner[0]), "market": owner[1], "position": owner[2], "tables": rows}


def validate_snapshot(snapshot, market):
    if market not in ("INDIA", "FX") or snapshot["market"] != market:
        raise ValueError("Wrong market")
    if set(snapshot) != {"profile", "market", "position", "tables"}:
        raise ValueError("Invalid snapshot header")
    if str(UUID(snapshot["profile"])) != snapshot["profile"]:
        raise ValueError("Noncanonical profile identity")
    rows = snapshot["tables"]
    count = snapshot["position"]
    if type(count) is not int or count < 0 or set(rows) != set(TABLES):
        raise ValueError("Invalid evidence snapshot")
    if any(type(rows[name]) is not list or len(rows[name]) != count for name in TABLES):
        raise ValueError("Incomplete snapshot")
    for table, expected in COLUMNS.items():
        if any(type(row) is not dict or row.keys() != expected for row in rows[table]):
            raise ValueError("Unexpected recovery columns")
    ids = [row["delivery"] for row in rows["observation"]]
    if len(set(ids)) != count or any([r["delivery"] for r in rows[name]] != sorted(ids) for name in TABLES):
        raise ValueError("Unreconciled delivery identities")
    positions = [r["position"] for r in rows["observation"]]
    if any(type(n) is not int for n in positions) or sorted(positions) != list(range(1, count + 1)):
        raise ValueError("Unreconciled positions")
    pages = {p["delivery"]: p for p in snapshot["tables"]["coverage_page"]}
    pending = {p["delivery"]: p for p in snapshot["tables"]["outbox"]}
    for row in snapshot["tables"]["observation"]:
        key = row["delivery"]
        if (
            not isinstance(key, str)
            or str(UUID(key)) != key
            or key not in pages
            or key not in pending
            or row["venue"] not in (("FX",) if market == "FX" else ("NSE", "BSE"))
        ):
            raise ValueError("Invalid restored delivery")
        task = pending[key]
        if (
            type(task["rights_epoch"]) is not int
            or task["rights_epoch"] != row["rights_epoch"]
            or type(task["generation"]) is not int
            or task["generation"] < 1
            or type(task["invalidated"]) is not bool
            or (
                task["processed_ms"] is not None
                and (type(task["processed_ms"]) is not int or task["processed_ms"] < row["observed_ms"])
            )
        ):
            raise ValueError("Invalid outbox")
        Receipt(
            UUID(key),
            row["source"],
            row["venue"],
            row["observed_ms"],
            row["payload"],
            row["interval_start"],
            row["interval_end"],
            row["rights_epoch"],
            pages[key]["expected"],
            pages[key]["page"],
        )


def _restore_rows(conn, profile: Profile, snapshot):
    """Only restore_fenced supplies reconciled rows. No privileges or seals are restored."""
    with conn.transaction():
        check_instance(conn, profile)
        dest = conn.execute(
            "SELECT profile,market FROM tf_evidence.owner WHERE mode='quarantined'"
            " AND NOT restored AND generation=0 AND position=0 FOR UPDATE"
        ).fetchone()
        if dest != (profile.profile, profile.market) or (str(dest[0]), dest[1]) != (
            snapshot["profile"],
            snapshot["market"],
        ):
            raise ValueError("Unverified restore destination")
        rows = snapshot["tables"]
        count = snapshot["position"]
        validate_snapshot(snapshot, dest[1])
        for name in TABLES:
            table = sql.Identifier(name)
            query = sql.SQL(
                "INSERT INTO tf_evidence.{0} SELECT * FROM jsonb_populate_recordset(NULL::tf_evidence.{0},%s)"
            ).format(table)
            conn.execute(query, (Jsonb(rows[name]),))
        conn.execute("UPDATE tf_evidence.owner SET position=%s,restored=true WHERE singleton", (count,))
        if canonical(export_rows(conn, profile)) != canonical(snapshot):
            raise ValueError("Receipt mismatch")


def seal_committed(conn, profile: Profile, generation: int, position: int) -> int:
    """Observe an already committed head in a new, privileged transaction on the writer session.

    Server time bounds when the whole committed prefix was observable. A new
    generation, rights epoch or position requires its own observation. Neither
    the intake role nor the publisher has write access to the seal.
    """
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise PermissionError("A separate postcommit transaction is required")
    if type(generation) is not int or generation < 1 or type(position) is not int or position < 0:
        raise ValueError("Invalid committed boundary")
    with conn.transaction():
        check_instance(conn, profile)
        head = conn.execute(
            "SELECT rights FROM tf_evidence.owner WHERE profile=%s AND market=%s AND generation=%s"
            " AND position=%s AND mode='collect' AND NOT restored" + _WRITER + " FOR UPDATE",
            (profile.profile, profile.market, generation, position),
        ).fetchone()
        if not head:
            raise PermissionError("Missing committed owner or changed position")
        (rights,) = head
        prior = conn.execute(
            "SELECT generation,rights,position,sealed_ms FROM tf_evidence.publication_seal WHERE profile=%s",
            (profile.profile,),
        ).fetchone()
        if prior and prior[:3] == (generation, rights, position):
            return prior[3]
        count, observed = conn.execute(
            "SELECT count(*),coalesce(max(observed_ms),0) FROM tf_evidence.observation"
        ).fetchone()
        (stamp,) = conn.execute("SELECT ceil(extract(epoch FROM clock_timestamp()) * 1000)::bigint").fetchone()
        if count != position or stamp < observed or (prior and stamp < prior[3]):
            raise PermissionError("Unproven committed time or position")
        conn.execute(
            """INSERT INTO tf_evidence.publication_seal VALUES (%s,%s,%s,%s,%s)
               ON CONFLICT (profile) DO UPDATE SET generation=excluded.generation, rights=excluded.rights,
                   position=excluded.position, sealed_ms=excluded.sealed_ms""",
            (profile.profile, generation, rights, position, stamp),
        )
        return stamp


def install_publisher(conn, profile: Profile):
    """Provision a profile-local publisher. No grants on storage tables or write functions."""
    role = sql.Identifier("tf_publisher_" + profile.profile.hex)
    with conn.transaction():
        check_instance(conn, profile)
        owner = conn.execute(
            "SELECT profile,market FROM tf_evidence.owner WHERE mode='quarantined'"
            " AND NOT restored AND generation=0 AND position=0 FOR UPDATE"
        ).fetchone()
        if owner != (profile.profile, profile.market):
            raise PermissionError("Requires an empty original profile")
        conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOINHERIT").format(role))
        # Only the fixed, no-argument identity check needs server metadata.
        # The service role receives neither pg_monitor nor raw observation access.
        conn.execute("""
            CREATE FUNCTION tf_evidence.publisher_instance()
            RETURNS TABLE(cluster_id text,version_num integer,directory text)
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp
            AS $body$
                SELECT system_identifier::text, current_setting('server_version_num')::int,
                       current_setting('data_directory')
                FROM pg_catalog.pg_control_system()
            $body$;
            REVOKE ALL ON FUNCTION tf_evidence.publisher_instance() FROM PUBLIC;
            CREATE VIEW tf_evidence.publication_head WITH (security_barrier=true) AS
                SELECT a.profile,a.market,a.generation,a.rights,a.position,s.sealed_ms
                FROM tf_evidence.owner a LEFT JOIN tf_evidence.publication_seal s
                    USING(profile,generation,rights,position)
                WHERE a.singleton AND NOT a.restored AND a.mode IN ('collect','read_only');
            CREATE VIEW tf_evidence.publication_pages WITH (security_barrier=true) AS
                SELECT o.delivery,o.venue,o.source,o.position,o.observed_ms,o.interval_start,o.interval_end,
                       c.page,c.expected,o.payload
                FROM tf_evidence.observation o
                JOIN tf_evidence.coverage_page c USING(delivery)
                JOIN tf_evidence.outbox b USING(delivery)
                CROSS JOIN tf_evidence.publication_head a
                WHERE b.generation=a.generation AND b.rights_epoch=a.rights AND o.rights_epoch=a.rights
                  AND a.sealed_ms IS NOT NULL AND NOT b.invalidated AND o.payload->>'format'='news.v1';
            CREATE FUNCTION tf_evidence.publication_valid(v text, feeds text[], cutoff bigint)
            RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp
            AS $body$
                SELECT EXISTS (SELECT FROM tf_evidence.publication_head WHERE sealed_ms <= cutoff) AND NOT EXISTS (
                    SELECT FROM tf_evidence.observation o
                    WHERE o.venue=v AND o.source=ANY(feeds) AND o.observed_ms<=cutoff
                      AND NOT EXISTS (SELECT FROM tf_evidence.publication_pages p WHERE p.delivery=o.delivery)
                )
            $body$;
            REVOKE ALL ON FUNCTION tf_evidence.publication_valid(text,text[],bigint) FROM PUBLIC;
        """)
        for command in (
            "GRANT USAGE ON SCHEMA tf_evidence TO {}",
            "GRANT EXECUTE ON FUNCTION tf_evidence.publisher_instance() TO {}",
            "GRANT EXECUTE ON FUNCTION tf_evidence.publication_valid(text,text[],bigint) TO {}",
            "GRANT SELECT ON tf_evidence.publication_head,tf_evidence.publication_pages TO {}",
        ):
            conn.execute(sql.SQL(command).format(role))
    return role


def install_reader(conn, profile: Profile):
    """Provision an inert, non-login coverage role. No grants on raw content or owner state."""
    role = sql.Identifier("tf_coverage_" + profile.profile.hex)
    with conn.transaction():
        check_instance(conn, profile)
        owner = conn.execute("SELECT profile,market,mode FROM tf_evidence.owner FOR UPDATE").fetchone()
        if owner != (profile.profile, profile.market, "quarantined"):
            raise PermissionError("Requires an isolated new profile")
        conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(role))
        conn.execute("""
            CREATE VIEW tf_evidence.current_pages WITH (security_barrier=true) AS
            SELECT o.source, o.venue, o.interval_start, o.interval_end, p.page, p.expected
            FROM tf_evidence.observation o JOIN tf_evidence.coverage_page p USING (delivery)
            JOIN tf_evidence.outbox b USING (delivery) CROSS JOIN tf_evidence.owner a
            WHERE a.mode IN ('read_only','collect') AND o.rights_epoch=a.rights
            AND b.rights_epoch=a.rights AND NOT b.invalidated AND b.generation=a.generation
        """)
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA tf_evidence TO {}").format(role))
        conn.execute(sql.SQL("GRANT SELECT ON tf_evidence.current_pages TO {}").format(role))
    return role


def fence(conn, profile: Profile, expected: int) -> int:
    """Revoke evidence intake and page visibility. Cannot enable a replacement owner."""
    if type(expected) is not int or expected < 1:
        raise ValueError("Invalid prior generation")
    with conn.transaction():
        check_instance(conn, profile)
        result = conn.execute(
            "UPDATE tf_evidence.owner SET generation=generation+1, mode='quarantined',writer_pid=NULL,writer_start=NULL"
            " WHERE profile=%s AND market=%s AND generation=%s AND mode='collect'" + _WRITER + " RETURNING generation",
            (profile.profile, profile.market, expected),
        ).fetchone()
        if result is None:
            raise PermissionError("No matching active generation")
        conn.execute("UPDATE tf_evidence.outbox SET invalidated=true WHERE NOT invalidated")
        return result[0]


@dataclass(frozen=True)
class RecoveryOrder:
    """Independent current authority for a fenced evidence store, never supplied by a backup."""

    checkpoint: Checkpoint
    removed: frozenset[UUID]
    retention_revision: int

    def __post_init__(self):
        mark = self.checkpoint
        if not isinstance(mark, Checkpoint) or min(mark.rights, mark.generation, mark.stop_revision) < 1:
            raise ValueError("Missing fenced boundary")
        if type(self.removed) is not frozenset or not all(isinstance(v, UUID) for v in self.removed):
            raise ValueError("Missing deletion register")
        if type(self.retention_revision) is not int or self.retention_revision < 1:
            raise ValueError("Missing retention revision")


def _news_items(payload):
    """Bind every revision and relay to the same upstream item, regardless of delivery or subject."""
    if payload.keys() != {"format", "notices"} or payload["format"] != "news.v1":
        return None
    if type(payload["notices"]) is not list:
        return None
    items = set()
    for notice in payload["notices"]:
        if not isinstance(notice, dict) or not all(
            isinstance(notice.get(k), str) and notice[k].strip() for k in ("origin", "id", "version")
        ):
            return None
        items.add((notice["origin"], notice["id"]))
    return items


def _tombstone(rows, order):
    """Apply withdrawals to the full witnessed base and tail before inserting any page."""
    removed = {str(v) for v in order.removed}
    if not removed.issubset(row["delivery"] for row in rows):
        raise ValueError("Deletion register has no witnessed delivery")
    if any(row["rights_epoch"] > order.checkpoint.rights for row in rows):
        raise ValueError("Stale rights register")
    removed.update(row["delivery"] for row in rows if row["rights_epoch"] < order.checkpoint.rights)
    if not removed:
        return
    withdrawn = set()
    for row in rows:
        if row["delivery"] in removed:
            items = _news_items(row["payload"])
            if items is None:
                # Unknown provenance cannot establish which copies may survive.
                if len(removed) != len(rows):
                    raise ValueError("Unknown withdrawal lineage")
            else:
                withdrawn.update(items)
    for row in rows:
        items = _news_items(row["payload"])
        if row["delivery"] in removed or items is None or not withdrawn.isdisjoint(items):
            # A mixed page is indivisible. Never reconstruct the retained part.
            row["payload"] = {"removed": True}


def reconcile_copy(base, tail, order: RecoveryOrder):
    """Verify a gapless committed prefix and its suffix, then tombstone before inserting any rows.

    Only covers tf_evidence. An external authority must supply the current order.
    No restored copy gains an owner, processing rights or visibility here.
    """
    mark = order.checkpoint
    validate_snapshot(base, mark.market)
    if base["profile"] != str(mark.profile) or base["position"] > mark.position:
        raise ValueError("Different evidence scope or newer image")
    missing = mark.position - base["position"]
    if type(tail) is not dict or set(tail) != set(TABLES):
        raise ValueError("Missing tail")
    tables = {}
    for name in TABLES:
        if type(tail[name]) is not list or len(tail[name]) != missing:
            raise ValueError("Incomplete tail")
        tables[name] = sorted(base["tables"][name] + tail[name], key=lambda row: row["delivery"])
    whole = dict(base, tables=tables, position=mark.position)
    validate_snapshot(whole, mark.market)
    encoded = canonical(whole).encode()
    if hashlib.sha256(encoded).hexdigest() != mark.receipt_digest:
        raise ValueError("Independent receipt does not match")
    # Construct a fresh copy. Old images and the independent register stay immutable.
    result = json.loads(encoded)
    validate_snapshot(result, mark.market)
    if any(not r["invalidated"] or r["generation"] >= mark.generation for r in result["tables"]["outbox"]):
        raise ValueError("Unfenced outbox")
    _tombstone(result["tables"]["observation"], order)
    return result


def restore_fenced(conn, profile: Profile, base, tail, authority):
    """Require matching independent state before and after a quarantined restore."""
    order = authority(profile.market, profile.profile)
    if not isinstance(order, RecoveryOrder) or (order.checkpoint.profile, order.checkpoint.market) != (
        profile.profile,
        profile.market,
    ):
        raise PermissionError("No current recovery authority")
    with conn.transaction():
        restored = reconcile_copy(base, tail, order)
        _restore_rows(conn, profile, restored)
        if authority(profile.market, profile.profile) != order:
            raise PermissionError("Rights, stop or receipt changed during restore")
        return receipt_digest(restored)
