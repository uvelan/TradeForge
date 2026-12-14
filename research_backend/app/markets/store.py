"""Storage isolated by venue, input identity and trading day."""

from .. import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS market_capture(
 id TEXT PRIMARY KEY, venue TEXT NOT NULL, provider TEXT NOT NULL, symbols TEXT NOT NULL,
 started INTEGER NOT NULL, deadline INTEGER NOT NULL, heartbeat INTEGER NOT NULL,
 state TEXT NOT NULL, observations INTEGER NOT NULL DEFAULT 0, gaps INTEGER NOT NULL DEFAULT 0,
 reason TEXT, ended INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS market_active_capture ON market_capture((1)) WHERE state='RUNNING';
CREATE TABLE IF NOT EXISTS market_quote(
 session TEXT NOT NULL REFERENCES market_capture(id), seq INTEGER NOT NULL,
 symbol TEXT NOT NULL, observed INTEGER NOT NULL, received INTEGER NOT NULL,
 bid INTEGER, ask INTEGER, last INTEGER, volume INTEGER, quality TEXT NOT NULL,
 PRIMARY KEY(session,seq)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS market_quote_symbol ON market_quote(session,symbol,seq);
CREATE INDEX IF NOT EXISTS market_last_observed ON market_quote(session,symbol,seq) WHERE quality='OBSERVED';
CREATE TABLE IF NOT EXISTS market_hours(
 id TEXT PRIMARY KEY, venue TEXT NOT NULL, symbol TEXT NOT NULL, day TEXT NOT NULL,
 provider TEXT NOT NULL, basis TEXT NOT NULL, count INTEGER NOT NULL, missing INTEGER NOT NULL,
 payload TEXT NOT NULL, created TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS market_history_lookup ON market_hours(venue,symbol,day);
CREATE TABLE IF NOT EXISTS market_study(
 id TEXT PRIMARY KEY, source TEXT NOT NULL REFERENCES market_hours(id),
 payload TEXT NOT NULL, journal TEXT NOT NULL REFERENCES journal_entries(id), created TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS market_source_studies ON market_study(source);
CREATE TABLE IF NOT EXISTS market_ticket(
 id TEXT PRIMARY KEY, venue TEXT NOT NULL, binding TEXT NOT NULL,
 payload TEXT NOT NULL, created INTEGER NOT NULL, expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS market_account_tickets ON market_ticket(binding, venue);
CREATE TABLE IF NOT EXISTS market_ticket_event(
 ticket TEXT NOT NULL REFERENCES market_ticket(id), phase TEXT NOT NULL, payload TEXT NOT NULL,
 created INTEGER NOT NULL, PRIMARY KEY(ticket,phase)
);
CREATE TABLE IF NOT EXISTS market_throttle(
 channel TEXT PRIMARY KEY, next_ms INTEGER NOT NULL
);
"""


def install(conn):
    conn.executescript(SCHEMA)
    for table in ("market_quote", "market_hours", "market_study", "market_ticket", "market_ticket_event"):
        for operation in ("UPDATE", "DELETE"):
            conn.execute(f"""CREATE TRIGGER IF NOT EXISTS protect_{table}_{operation.lower()}
                BEFORE {operation} ON {table} BEGIN
                SELECT RAISE(ABORT, 'immutable market evidence'); END""")


def expire(conn, now):
    conn.execute("""UPDATE market_capture SET state='INTERRUPTED',ended=?,reason='Recorder heartbeat lost'
                    WHERE state='RUNNING' AND heartbeat<?""", (now, now - 45000))


def finish(key, state, reason, now):
    with db.transaction() as conn:
        conn.execute("""UPDATE market_capture SET state=?,reason=?,ended=?
                        WHERE id=? AND state='RUNNING'""", (state, reason, now, key))
