"""Local evidence store primitives. No implicit connection, activation or trading grants."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import UUID

from psycopg import sql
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
            r["generation"] > restored.generation or r["rights_epoch"] > restored.rights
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
                writer_pid integer,
                writer_start timestamptz,
                CHECK ((writer_pid IS NOT NULL AND writer_start IS NOT NULL AND mode='collect')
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
                rights_epoch bigint NOT NULL CHECK (rights_epoch >= 0),
                payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object')
            );
            CREATE TABLE tf_evidence.coverage_page (
                delivery uuid PRIMARY KEY REFERENCES tf_evidence.observation,
                page integer NOT NULL CHECK (page > 0),
                expected integer NOT NULL CHECK (expected >= page)
            );
            CREATE TABLE tf_evidence.outbox (
                delivery uuid PRIMARY KEY REFERENCES tf_evidence.observation,
                generation bigint NOT NULL CHECK (generation > 0),
                rights_epoch bigint NOT NULL CHECK (rights_epoch >= 0),
                processed_ms bigint CHECK (processed_ms >= 0),
                invalidated boolean NOT NULL DEFAULT false
            );
        """)
        conn.execute("INSERT INTO tf_evidence.owner (profile,market) VALUES (%s,%s)", (profile.profile, profile.market))


_WRITER = (
    " AND writer_pid=pg_catalog.pg_backend_pid() AND writer_start="
    " (SELECT backend_start FROM pg_catalog.pg_stat_activity WHERE pid=pg_catalog.pg_backend_pid())"
)


def capture(conn, profile: Profile, generation: int, receipt: Receipt) -> int:
    """Atomic idempotent page receipt. Never treat a page as a complete interval."""
    if type(generation) is not int or generation <= 0:
        raise ValueError("Invalid writer generation")
    if receipt.venue not in (("FX",) if profile.market == "FX" else ("NSE", "BSE")):
        raise ValueError("Wrong venue")
    payload = payload_copy(receipt.payload)
    with conn.transaction():
        check_instance(conn, profile)
        head = conn.execute(
            "SELECT position FROM tf_evidence.owner WHERE profile=%s AND market=%s"
            " AND generation=%s AND rights=%s AND mode='collect'" + _WRITER + " FOR UPDATE",
            (profile.profile, profile.market, generation, receipt.rights_epoch),
        ).fetchone()
        if head is None:
            raise PermissionError("Unavailable or stale owner")
        old = conn.execute(
            "SELECT position,source,venue,observed_ms,payload,page,expected,interval_start,interval_end,rights_epoch FROM tf_evidence.observation"
            " JOIN tf_evidence.coverage_page USING (delivery) WHERE delivery=%s",
            (receipt.delivery,),
        ).fetchone()
        if old:
            if canonical(old[1:]) != canonical(
                (
                    receipt.source,
                    receipt.venue,
                    receipt.observed_ms,
                    payload,
                    receipt.page,
                    receipt.expected_pages,
                    receipt.interval_start,
                    receipt.interval_end,
                    receipt.rights_epoch,
                )
            ):
                raise ValueError("Conflicting delivery")
            return old[0]
        position = head[0] + 1
        conn.execute(
            "INSERT INTO tf_evidence.observation (delivery,position,source,venue,observed_ms,payload,"
            "interval_start,interval_end,rights_epoch) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                receipt.delivery,
                position,
                receipt.source,
                receipt.venue,
                receipt.observed_ms,
                Jsonb(payload),
                receipt.interval_start,
                receipt.interval_end,
                receipt.rights_epoch,
            ),
        )
        conn.execute(
            "INSERT INTO tf_evidence.coverage_page VALUES (%s,%s,%s)",
            (receipt.delivery, receipt.page, receipt.expected_pages),
        )
        conn.execute(
            "INSERT INTO tf_evidence.outbox (delivery,generation,rights_epoch) VALUES (%s,%s,%s)",
            (receipt.delivery, generation, receipt.rights_epoch),
        )
        conn.execute("UPDATE tf_evidence.owner SET position=%s WHERE singleton", (position,))
        return position


TABLES = ("observation", "coverage_page", "outbox")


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
            key not in pages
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


def restore_rows(conn, profile: Profile, snapshot):
    """Restore into a newly installed quarantine. Independent verification is still mandatory."""
    with conn.transaction():
        check_instance(conn, profile)
        dest = conn.execute(
            "SELECT profile,market FROM tf_evidence.owner WHERE mode='quarantined'"
            " AND generation=0 AND position=0 FOR UPDATE"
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
        conn.execute("UPDATE tf_evidence.owner SET position=%s WHERE singleton", (count,))
        if canonical(export_rows(conn, profile)) != canonical(snapshot):
            raise ValueError("Receipt mismatch")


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
