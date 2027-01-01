"""Atomic case storage for isolated rehearsal. No dispatcher or broker integration."""

from contextlib import contextmanager
from copy import deepcopy
from threading import Lock


class FixtureStore:
    def __init__(self):
        self._rows = {}
        self._lock = Lock()

    @contextmanager
    def transaction(self, key):
        with self._lock:
            state = deepcopy(self._rows.get(key, {}))
            yield state
            self._rows[key] = deepcopy(state)


class PostgresStore:
    """On a test-only connection. Owner transitions serialize with case commits."""

    def __init__(self, conn, profile):
        self._conn = conn
        self._profile = profile

    def install(self):
        from tradeforge.storage_profiles import check_instance

        with self._conn.transaction():
            check_instance(self._conn, self._profile)
            self._conn.execute("""CREATE TABLE tf_evidence.investigation(
                id text PRIMARY KEY, state jsonb NOT NULL
            )""")
            self._conn.execute("""
                CREATE FUNCTION tf_evidence.invalidate_investigation() RETURNS trigger
                LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $tag$
                BEGIN
                    UPDATE tf_evidence.investigation
                    SET state=(state - 'outbox') || jsonb_build_object('invalid',true,'correction',id)
                    WHERE state ? 'outbox';
                    RETURN NEW;
                END;
                $tag$;
                REVOKE EXECUTE ON FUNCTION tf_evidence.invalidate_investigation() FROM PUBLIC;
                CREATE TRIGGER retire_investigation AFTER UPDATE OF generation,rights,position,mode
                ON tf_evidence.owner FOR EACH ROW
                WHEN ((OLD.generation,OLD.rights,OLD.position,OLD.mode)
                      IS DISTINCT FROM (NEW.generation,NEW.rights,NEW.position,NEW.mode))
                EXECUTE FUNCTION tf_evidence.invalidate_investigation();
            """)

    @contextmanager
    def transaction(self, key):
        from psycopg.pq import TransactionStatus
        from psycopg.types.json import Jsonb

        c = self._conn
        if c.info.transaction_status != TransactionStatus.IDLE:
            raise PermissionError("Independent transaction required")
        with c.transaction():
            head = c.execute(
                "SELECT profile,market,generation,rights,position,mode FROM tf_evidence.owner FOR SHARE"
            ).fetchone()
            if not head or head[:2] != (self._profile.profile, self._profile.market) or head[5] != "collect":
                raise PermissionError("Unavailable profile")
            c.execute("INSERT INTO tf_evidence.investigation VALUES(%s,'{}') ON CONFLICT DO NOTHING", (key,))
            state = c.execute("SELECT state FROM tf_evidence.investigation WHERE id=%s FOR UPDATE", (key,)).fetchone()[
                0
            ]
            if state.get("owner", [*head[2:5], str(head[0]), head[1] == "FX"]) != [
                *head[2:5],
                str(head[0]),
                head[1] == "FX",
            ]:
                raise PermissionError("Invalidated case")
            state["owner"] = [*head[2:5], str(head[0]), head[1] == "FX"]
            yield state
            c.execute("UPDATE tf_evidence.investigation SET state=%s WHERE id=%s", (Jsonb(state), key))
