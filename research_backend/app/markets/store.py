"""Storage isolated by venue, input identity and trading day."""

from .. import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_research(
 id TEXT PRIMARY KEY,venue TEXT NOT NULL,symbol TEXT NOT NULL,kind TEXT NOT NULL,
 name TEXT NOT NULL,revision INTEGER NOT NULL,created TEXT NOT NULL,
 payload TEXT NOT NULL CHECK(json_valid(payload)),journal TEXT REFERENCES journal_entries(id),
 UNIQUE(venue,symbol,kind,name,revision)
);
CREATE UNIQUE INDEX IF NOT EXISTS daily_journal ON daily_research(journal) WHERE journal IS NOT NULL;
CREATE INDEX IF NOT EXISTS daily_scope ON daily_research(venue,symbol,kind,created);
CREATE TABLE IF NOT EXISTS cash_journal_link(
 journal TEXT PRIMARY KEY REFERENCES journal_entries(id),venue TEXT NOT NULL,symbol TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS cash_journal_scope ON cash_journal_link(venue,symbol);
CREATE TABLE IF NOT EXISTS cash_rule(
 id TEXT PRIMARY KEY,venue TEXT NOT NULL,name TEXT NOT NULL,revision INTEGER NOT NULL,
 payload TEXT NOT NULL,created INTEGER NOT NULL,UNIQUE(venue,name,revision)
);
CREATE TABLE IF NOT EXISTS desk_report(
 id TEXT PRIMARY KEY,kind TEXT NOT NULL,created INTEGER NOT NULL,payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS desk_report_kind ON desk_report(kind,created);
CREATE TABLE IF NOT EXISTS desk_forward(
 id TEXT PRIMARY KEY,session TEXT NOT NULL REFERENCES market_capture(id),
 config TEXT NOT NULL,state TEXT NOT NULL,cursor INTEGER NOT NULL,created INTEGER NOT NULL,
 status TEXT NOT NULL, updated INTEGER NOT NULL, UNIQUE(session,config)
);
CREATE INDEX IF NOT EXISTS desk_forward_created ON desk_forward(created,id);
CREATE TABLE IF NOT EXISTS paper_journal(
 account TEXT PRIMARY KEY REFERENCES desk_forward(id), ledger TEXT NOT NULL,
 journal TEXT NOT NULL REFERENCES journal_entries(id), evidence TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_evaluation(
 account TEXT NOT NULL REFERENCES desk_forward(id), session TEXT NOT NULL,
 seq INTEGER NOT NULL, evaluated INTEGER NOT NULL, reason TEXT NOT NULL,
 PRIMARY KEY(account,session,seq)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS paper_batch(
 account TEXT NOT NULL, session TEXT NOT NULL, first_seq INTEGER NOT NULL, last_seq INTEGER NOT NULL,
 capture TEXT NOT NULL, checkpoint TEXT, result TEXT NOT NULL, PRIMARY KEY(account,session,first_seq)
);
CREATE TABLE IF NOT EXISTS paper_audit(
 id INTEGER PRIMARY KEY, created INTEGER NOT NULL, account TEXT NOT NULL, action TEXT NOT NULL,
 evidence TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS desk_fact(
 id TEXT PRIMARY KEY,venue TEXT NOT NULL,symbol TEXT NOT NULL,kind TEXT NOT NULL,
 known INTEGER NOT NULL,payload TEXT NOT NULL,received INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS desk_fact_query ON desk_fact(venue,kind,symbol,known);
CREATE INDEX IF NOT EXISTS desk_fact_rank ON desk_fact(venue,kind,symbol,known DESC,received DESC,id DESC);
CREATE INDEX IF NOT EXISTS desk_news_window ON desk_fact(venue,kind,known,received,symbol);
CREATE TABLE IF NOT EXISTS archive_cohort(
 job TEXT PRIMARY KEY, selection TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS archive_page(
 job TEXT NOT NULL, page INTEGER NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, lease INTEGER NOT NULL DEFAULT 0, receipt TEXT, reason TEXT,
 PRIMARY KEY(job,page)
);
CREATE INDEX IF NOT EXISTS archive_queue ON archive_page(status,lease);
CREATE TABLE IF NOT EXISTS archive_follow(
 job TEXT PRIMARY KEY, through TEXT NOT NULL, request TEXT NOT NULL,
 enabled INTEGER NOT NULL, reason TEXT
);
CREATE TABLE IF NOT EXISTS routine_claim(
 venue TEXT NOT NULL, day TEXT NOT NULL, phase TEXT NOT NULL, expires INTEGER NOT NULL,
 attempts INTEGER NOT NULL, token TEXT NOT NULL, receipt TEXT, PRIMARY KEY(venue,day,phase)
);
CREATE TABLE IF NOT EXISTS desk_policy(
 key TEXT PRIMARY KEY, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS desk_command(
 id TEXT PRIMARY KEY, binding TEXT NOT NULL, created INTEGER NOT NULL,
 payload TEXT NOT NULL,status TEXT NOT NULL,proof TEXT
);
CREATE INDEX IF NOT EXISTS desk_pending ON desk_command(binding,status);
CREATE TABLE IF NOT EXISTS drift_ack(
 id TEXT PRIMARY KEY, created INTEGER NOT NULL, evidence TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS desk_alert(
 id TEXT PRIMARY KEY,session TEXT NOT NULL REFERENCES market_capture(id),symbol TEXT NOT NULL,
 edge TEXT NOT NULL,level INTEGER NOT NULL,after_seq INTEGER NOT NULL,created INTEGER NOT NULL,
 status TEXT NOT NULL,observed INTEGER,price INTEGER,seq INTEGER
);
CREATE INDEX IF NOT EXISTS desk_active_alerts ON desk_alert(session,symbol,status);
CREATE TABLE IF NOT EXISTS desk_transport(
 session TEXT NOT NULL,first_seq INTEGER NOT NULL,mode TEXT NOT NULL,stamp INTEGER NOT NULL,
 PRIMARY KEY(session,first_seq)
);
CREATE TABLE IF NOT EXISTS desk_book(
 session TEXT NOT NULL, seq INTEGER NOT NULL, buy_qty INTEGER NOT NULL, sell_qty INTEGER NOT NULL,
 PRIMARY KEY(session,seq), FOREIGN KEY(session,seq) REFERENCES market_quote(session,seq)
) WITHOUT ROWID;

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
CREATE TABLE IF NOT EXISTS cash_revision(
 id TEXT PRIMARY KEY REFERENCES market_hours(id), scope TEXT NOT NULL, blocked INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS cash_scope ON cash_revision(scope);
CREATE TABLE IF NOT EXISTS cash_conflict(
 scope TEXT NOT NULL, original TEXT NOT NULL, revision TEXT NOT NULL, reason TEXT NOT NULL,
 PRIMARY KEY(scope,original,revision)
);
CREATE TABLE IF NOT EXISTS cash_resolution(
 scope TEXT NOT NULL, selected TEXT NOT NULL, reviewer TEXT NOT NULL, rationale TEXT NOT NULL,
 created INTEGER NOT NULL, evidence TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS market_study(
 id TEXT PRIMARY KEY, source TEXT NOT NULL REFERENCES market_hours(id),
 payload TEXT NOT NULL, journal TEXT NOT NULL REFERENCES journal_entries(id), created TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS market_source_studies ON market_study(source);
CREATE TABLE IF NOT EXISTS study_attempt(
 study TEXT PRIMARY KEY REFERENCES market_study(id), topic TEXT NOT NULL, answer TEXT NOT NULL,
 correct INTEGER NOT NULL CHECK(correct IN (0,1)), created INTEGER NOT NULL
);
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
    from . import disputes
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        disputes.migrate(conn)
    for table in ("daily_research","cash_journal_link","study_attempt","paper_journal","drift_ack","paper_batch","cash_conflict","cash_resolution","paper_evaluation","paper_audit","cash_rule","desk_report", "desk_fact", "desk_transport", "desk_book", "market_quote", "market_hours", "market_study", "market_ticket", "market_ticket_event"):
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
