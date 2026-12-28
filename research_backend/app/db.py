"""Small, explicit SQL repository with per-operation connections.

Use UTC ISO 8601 with Z. Enforced immutable event/version tables.
"""
from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime, timezone
import re
import sqlite3
from .config import DATABASE


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')

SCHEMA = '''
CREATE TABLE IF NOT EXISTS midnight_learning_runs (
    run_id TEXT PRIMARY KEY, workflow TEXT NOT NULL CHECK(workflow IN ('reference','adaptive')),
    feed TEXT NOT NULL, receipt TEXT NOT NULL CHECK(json_valid(receipt)),
    digest TEXT NOT NULL, imported_at TEXT NOT NULL,
    UNIQUE(workflow, feed, digest)
);
CREATE TABLE IF NOT EXISTS midnight_quality_runs (
    run_id TEXT PRIMARY KEY REFERENCES midnight_learning_runs(run_id),
    receipt TEXT NOT NULL CHECK(json_valid(receipt)), imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS midnight_quality_windows (
    run_id TEXT NOT NULL REFERENCES midnight_quality_runs(run_id),
    symbol TEXT NOT NULL CHECK(symbol IN ('GBPUSD','AUDUSD')),
    day TEXT NOT NULL, decision INTEGER NOT NULL, bucket INTEGER NOT NULL CHECK(bucket BETWEEN 0 AND 11),
    ticks INTEGER NOT NULL CHECK(ticks>0), age_ms INTEGER NOT NULL CHECK(age_ms BETWEEN 0 AND 5000),
    spread INTEGER NOT NULL CHECK(spread BETWEEN 0 AND 15),
    outcome TEXT NOT NULL CHECK(outcome IN ('clean','stale','wide')),
    PRIMARY KEY(run_id,symbol,day,decision)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS midnight_quality_decisions (
    run_id TEXT NOT NULL REFERENCES midnight_quality_runs(run_id),
    case_id TEXT NOT NULL, symbol TEXT NOT NULL, day TEXT NOT NULL, decision INTEGER NOT NULL,
    pattern TEXT NOT NULL, side TEXT NOT NULL, forecast TEXT CHECK(json_valid(forecast)),
    control TEXT NOT NULL CHECK(json_valid(control)), result TEXT NOT NULL CHECK(json_valid(result)),
    filled INTEGER CHECK(filled IN (0,1)), resolved INTEGER NOT NULL,
    PRIMARY KEY(run_id,case_id), UNIQUE(run_id,symbol,day,decision)
);
CREATE TABLE IF NOT EXISTS midnight_observations (
    run_id TEXT NOT NULL REFERENCES midnight_learning_runs(run_id),
    case_id TEXT NOT NULL, event_key TEXT NOT NULL,
    symbol TEXT NOT NULL CHECK(symbol IN ('GBPUSD','AUDUSD')), day TEXT NOT NULL,
    decision INTEGER NOT NULL, side TEXT NOT NULL CHECK(side IN ('short','long')),
    pattern TEXT NOT NULL, partition_hash TEXT NOT NULL, features TEXT NOT NULL CHECK(json_valid(features)),
    PRIMARY KEY(run_id, case_id), UNIQUE(run_id,event_key)
);
CREATE INDEX IF NOT EXISTS midnight_event_lookup ON midnight_observations(event_key);
CREATE INDEX IF NOT EXISTS midnight_prior_lookup ON midnight_observations(run_id,symbol,pattern,side,day);
CREATE TABLE IF NOT EXISTS midnight_outcomes (
    run_id TEXT NOT NULL, case_id TEXT NOT NULL, state TEXT NOT NULL,
    blocker TEXT, terminal_reason TEXT, net_r REAL, resolved_at INTEGER NOT NULL,
    replay TEXT NOT NULL, evidence TEXT NOT NULL CHECK(json_valid(evidence)),
    PRIMARY KEY(run_id,case_id),
    FOREIGN KEY(run_id,case_id) REFERENCES midnight_observations(run_id,case_id),
    CHECK((state='closed' AND net_r IS NOT NULL) OR
          (state IN ('rejected','unfilled','invalidated','unresolved','filled') AND net_r IS NULL))
);
CREATE TABLE IF NOT EXISTS midnight_operator_decisions (
    case_id TEXT PRIMARY KEY, session TEXT NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload))
);
CREATE INDEX IF NOT EXISTS midnight_operator_session ON midnight_operator_decisions(session);
CREATE TABLE IF NOT EXISTS smt_event_history (
    event_key TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('SMT_CANDIDATE','SMT_CONFIRMED','SMT_INVALIDATED')),
    event_time INTEGER NOT NULL,
    payload TEXT NOT NULL CHECK(json_valid(payload)),
    PRIMARY KEY(event_key, status)
);
CREATE INDEX IF NOT EXISTS smt_history_time ON smt_event_history(event_time DESC);
CREATE INDEX IF NOT EXISTS smt_history_scope ON smt_event_history(scope_key, event_time);
CREATE TABLE IF NOT EXISTS smt_source_corrections (
    event_key TEXT PRIMARY KEY,
    scope_key TEXT NOT NULL,
    event_time INTEGER NOT NULL,
    payload TEXT NOT NULL CHECK(json_valid(payload))
);
CREATE TABLE IF NOT EXISTS smt_alerts (
    event_key TEXT PRIMARY KEY,
    scope_key TEXT NOT NULL,
    event_time INTEGER NOT NULL,
    payload TEXT NOT NULL CHECK(json_valid(payload))
);
CREATE INDEX IF NOT EXISTS smt_alerts_scope_time ON smt_alerts(scope_key, event_time DESC);
CREATE TABLE IF NOT EXISTS smt_monitor (
    id INTEGER PRIMARY KEY CHECK(id=1),
    configuration TEXT NOT NULL CHECK(json_valid(configuration)),
    enabled_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS smt_watch_checkpoint (
    generation INTEGER PRIMARY KEY, payload TEXT NOT NULL CHECK(json_valid(payload))
);
CREATE TABLE IF NOT EXISTS smt_monitor_lease (
    id INTEGER PRIMARY KEY CHECK(id=1) REFERENCES smt_monitor(id) ON DELETE CASCADE,
    generation INTEGER NOT NULL,
    owner TEXT NOT NULL,
    expires_ns INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS trades (
    id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL CHECK(symbol IN ('EURUSD','GBPUSD','AUDUSD','USDJPY','XAUUSD')),
    direction TEXT NOT NULL CHECK(direction IN ('BUY','SELL')),
    status TEXT NOT NULL CHECK(status IN ('PLANNED','REVIEWED','CANCELLED','CLOSED')) DEFAULT 'PLANNED',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS strategy_plan_origins (
    run_id TEXT NOT NULL, case_id TEXT NOT NULL, cutoff INTEGER NOT NULL,
    trade_id TEXT NOT NULL UNIQUE REFERENCES trades(id),
    evidence TEXT NOT NULL CHECK(json_valid(evidence)),
    PRIMARY KEY(run_id,case_id,cutoff)
);
CREATE TABLE IF NOT EXISTS strategy_versions (
    strategy_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version > 0),
    version_id TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('DRAFT','READY_FOR_EVALUATION','ARCHIVED')),
    configuration_fingerprint TEXT NOT NULL,
    definition TEXT NOT NULL CHECK(json_valid(definition)),
    PRIMARY KEY(strategy_id,version)
);
CREATE TABLE IF NOT EXISTS strategy_midnight_runs (
    id TEXT PRIMARY KEY,
    strategy_version_id TEXT NOT NULL REFERENCES strategy_versions(version_id),
    created_at TEXT NOT NULL,
    payload TEXT NOT NULL CHECK(json_valid(payload))
);
CREATE INDEX IF NOT EXISTS strategy_midnight_version ON strategy_midnight_runs(strategy_version_id, created_at);
CREATE TABLE IF NOT EXISTS strategy_evaluations (
    id TEXT PRIMARY KEY,
    strategy_version_id TEXT NOT NULL REFERENCES strategy_versions(version_id),
    payload TEXT NOT NULL CHECK(json_valid(payload)),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS strategy_decisions (
    run_id TEXT NOT NULL REFERENCES strategy_evaluations(id),
    cutoff INTEGER NOT NULL CHECK(cutoff >= 0),
    id TEXT NOT NULL UNIQUE,
    previous_id TEXT REFERENCES strategy_decisions(id),
    payload TEXT NOT NULL CHECK(json_valid(payload)),
    created_at TEXT NOT NULL,
    PRIMARY KEY(run_id,cutoff)
);
CREATE TABLE IF NOT EXISTS month_replay_manifests (
    session TEXT PRIMARY KEY, month TEXT NOT NULL, binding TEXT NOT NULL CHECK(json_valid(binding))
);
CREATE TABLE IF NOT EXISTS month_replay_steps (
    session TEXT NOT NULL, idx INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)),
    digest TEXT NOT NULL, PRIMARY KEY(session,idx)
);
CREATE TABLE IF NOT EXISTS statement_versions (
 id TEXT PRIMARY KEY, series TEXT NOT NULL, version INTEGER NOT NULL, previous TEXT REFERENCES statement_versions(id),
 raw BLOB NOT NULL, UNIQUE(series, version)
);
CREATE TABLE IF NOT EXISTS statement_progress (
 id TEXT PRIMARY KEY REFERENCES statement_versions(id), cursor INTEGER NOT NULL, state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS statement_traces (
 id TEXT REFERENCES statement_versions(id), ordinal INTEGER NOT NULL, row_id TEXT NOT NULL, payload TEXT NOT NULL,
 PRIMARY KEY(id,ordinal), UNIQUE(id,row_id)
);
CREATE TABLE IF NOT EXISTS statement_reports (
 id TEXT PRIMARY KEY REFERENCES statement_versions(id), payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plan_versions (
    id TEXT PRIMARY KEY,
    trade_id TEXT NOT NULL REFERENCES trades(id),
    version INTEGER NOT NULL CHECK(version>0),
    payload TEXT NOT NULL CHECK(json_valid(payload)),
    created_at TEXT NOT NULL,
    UNIQUE(trade_id,version)
);
CREATE INDEX IF NOT EXISTS plan_signal_link ON plan_versions(json_extract(payload,'$.signal_reference.event_key'));
CREATE TABLE IF NOT EXISTS decision_review_steps (
    trade_id TEXT NOT NULL, version INTEGER NOT NULL, step TEXT NOT NULL,
    payload TEXT NOT NULL CHECK(json_valid(payload)), created_at TEXT NOT NULL,
    PRIMARY KEY(trade_id,version,step),
    FOREIGN KEY(trade_id,version) REFERENCES plan_versions(trade_id,version)
);
CREATE TABLE IF NOT EXISTS plan_paper_events (
    trade_id TEXT NOT NULL, version INTEGER NOT NULL, sequence INTEGER NOT NULL CHECK(sequence BETWEEN 1 AND 1024),
    payload TEXT NOT NULL CHECK(json_valid(payload)), PRIMARY KEY(trade_id,sequence),
    FOREIGN KEY(trade_id,version) REFERENCES plan_versions(trade_id,version)
);
CREATE TABLE IF NOT EXISTS trade_events (
    id TEXT PRIMARY KEY,
    trade_id TEXT NOT NULL REFERENCES trades(id),
    sequence INTEGER NOT NULL CHECK(sequence>0),
    kind TEXT NOT NULL,
    payload TEXT NOT NULL CHECK(json_valid(payload)),
    at TEXT NOT NULL,
    UNIQUE(trade_id,sequence)
);
CREATE TABLE IF NOT EXISTS ai_packages (
    id TEXT PRIMARY KEY,
    trade_id TEXT REFERENCES trades(id),
    plan_version INTEGER,
    knowledge_cutoff TEXT NOT NULL,
    location TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((trade_id IS NOT NULL AND plan_version IS NOT NULL)
        OR (trade_id IS NULL AND plan_version IS NULL))
);
CREATE TABLE IF NOT EXISTS recorded_package_sources (
    package_id TEXT PRIMARY KEY REFERENCES ai_packages(id),
    replay_session TEXT NOT NULL REFERENCES month_replay_manifests(session)
);
CREATE INDEX IF NOT EXISTS recorded_package_sessions ON recorded_package_sources(replay_session);
CREATE TABLE IF NOT EXISTS ai_reviews (
    id TEXT PRIMARY KEY,
    package_id TEXT NOT NULL REFERENCES ai_packages(id),
    assessment TEXT NOT NULL CHECK(assessment IN ('SUPPORTED','CONDITIONAL','REJECTED','INSUFFICIENT_DATA')),
    response TEXT NOT NULL CHECK(json_valid(response)),
    verification TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(package_id, response)
);
CREATE TABLE IF NOT EXISTS ai_review_originals (
  review_id TEXT PRIMARY KEY REFERENCES ai_reviews(id),
  body BLOB NOT NULL,
  sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_review_integrity (
  review_id TEXT PRIMARY KEY REFERENCES ai_review_originals(review_id),
  status TEXT NOT NULL,
  duplicate_key TEXT,
  corrects_review_id TEXT REFERENCES ai_reviews(id)
);
CREATE TABLE IF NOT EXISTS ai_review_submissions (
    id TEXT PRIMARY KEY,
    review_id TEXT NOT NULL REFERENCES ai_review_originals(review_id),
    sequence INTEGER NOT NULL CHECK(sequence>0),
    body BLOB NOT NULL,
    sha256 TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    classification TEXT NOT NULL CHECK(classification IN ('NEW_REVIEW','EXACT_DUPLICATE','EQUIVALENT_JSON')),
    UNIQUE(review_id,sequence)
);
CREATE INDEX IF NOT EXISTS ai_review_submission_lookup ON ai_review_submissions(review_id,sha256);
CREATE TABLE IF NOT EXISTS ai_review_decisions (
    review_id TEXT NOT NULL REFERENCES ai_reviews(id),
    sequence INTEGER NOT NULL CHECK(sequence>0),
    decision TEXT NOT NULL CHECK(decision IN ('ACCEPTED','REJECTED','NEEDS_FOLLOW_UP')),
    rationale TEXT NOT NULL CHECK(length(rationale) BETWEEN 1 AND 2500),
    created_at TEXT NOT NULL,
    PRIMARY KEY(review_id, sequence)
);
CREATE TABLE IF NOT EXISTS trade_outcomes (
    trade_id TEXT PRIMARY KEY REFERENCES trades(id),
    pnl_usd TEXT NOT NULL,
    result_r TEXT NOT NULL,
    notes TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS earlier_outcomes ON trade_outcomes(recorded_at DESC,trade_id DESC);
CREATE TABLE IF NOT EXISTS chart_exercises (
    digest TEXT PRIMARY KEY, recording TEXT NOT NULL REFERENCES tick_runs(recording_id),
    choice TEXT NOT NULL, reasoning TEXT NOT NULL, journal_id TEXT UNIQUE NOT NULL REFERENCES journal_entries(id)
);
CREATE TABLE IF NOT EXISTS execution_studies (
    digest TEXT PRIMARY KEY, configuration TEXT NOT NULL, evidence TEXT NOT NULL, created TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS datasets (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL CHECK(provider IN ('MT5','DUKASCOPY')),
    feed_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    kind TEXT NOT NULL,
    timeframe TEXT,
    price_basis TEXT NOT NULL,
    rows_count INTEGER NOT NULL,
    first_time TEXT NOT NULL,
    last_time TEXT NOT NULL,
    relative_path TEXT NOT NULL UNIQUE,
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recorded_strategy_checkpoints (
    session_id TEXT NOT NULL, cutoff_ms INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)),
    payload_hash TEXT NOT NULL, PRIMARY KEY(session_id,cutoff_ms)
);
CREATE INDEX IF NOT EXISTS recorded_checkpoints_by_run ON recorded_strategy_checkpoints(json_extract(payload,'$.binding.run_id'));
CREATE TABLE IF NOT EXISTS historical_bi5_sources (
    sha256 TEXT PRIMARY KEY NOT NULL,
    payload BLOB NOT NULL CHECK(length(payload) BETWEEN 1 AND 40000000)
);
CREATE TABLE IF NOT EXISTS historical_imports (
    feed_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    source_start INTEGER NOT NULL,
    source_end INTEGER NOT NULL CHECK(source_end > source_start),
    source_sha256 TEXT NOT NULL,
    acquired_at TEXT NOT NULL,
    manifest TEXT NOT NULL CHECK(json_valid(manifest)),
    PRIMARY KEY(feed_id,symbol,source_start,source_end)
);
CREATE TABLE IF NOT EXISTS imported_fills (
    id TEXT PRIMARY KEY,
    broker_key TEXT NOT NULL,
    deal_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    payload TEXT NOT NULL CHECK(json_valid(payload)),
    imported_at TEXT NOT NULL,
    UNIQUE(broker_key,deal_id)
);
CREATE TABLE IF NOT EXISTS journal_entries (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('T','Q','CHART','RM','M','R')),
    sequence INTEGER NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(kind,sequence)
);
CREATE TABLE IF NOT EXISTS journal_signal_links (
    entry_id TEXT PRIMARY KEY REFERENCES journal_entries(id),
    event_key TEXT NOT NULL,
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chart_drawing_versions (
    scope TEXT NOT NULL,
    revision INTEGER NOT NULL,
    payload TEXT NOT NULL CHECK(json_valid(payload)),
    created_at TEXT NOT NULL,
    PRIMARY KEY(scope,revision)
);
CREATE TABLE IF NOT EXISTS backtest_runs (
    id TEXT PRIMARY KEY,
    summary TEXT NOT NULL CHECK(json_valid(summary)),
    payload TEXT NOT NULL CHECK(json_valid(payload)),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS backtest_time ON backtest_runs(created_at DESC,id);
CREATE TABLE IF NOT EXISTS replay_sessions (
    id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    source TEXT NOT NULL,
    payload TEXT NOT NULL CHECK(json_valid(payload)),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS replay_confluence_receipts (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES replay_sessions(id),
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS replay_confluence_receipts_clock ON replay_confluence_receipts(
    session_id, json_extract(payload,'$.profile'), json_extract(payload,'$.cutoff') DESC, id DESC
) WHERE json_valid(payload);
CREATE TABLE IF NOT EXISTS replay_checkpoints (
    session_id TEXT PRIMARY KEY REFERENCES replay_sessions(id),
    position INTEGER NOT NULL,
    bookmarks TEXT NOT NULL CHECK(json_valid(bookmarks)),
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS replay_selections (
    session_id TEXT PRIMARY KEY REFERENCES replay_checkpoints(session_id),
    view TEXT NOT NULL,
    candle_time INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS replay_context ON replay_sessions(symbol,timeframe,source,created_at DESC);
CREATE TABLE IF NOT EXISTS chart_snapshots (
    id TEXT PRIMARY KEY,
    metadata TEXT NOT NULL CHECK(json_valid(metadata)),
    png BLOB NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS snapshot_signal ON chart_snapshots(json_extract(metadata,'$.signal_reference.event_key'));
CREATE TABLE IF NOT EXISTS journal_entry_context (
    entry_id TEXT PRIMARY KEY REFERENCES journal_entries(id),
    payload TEXT NOT NULL CHECK(json_valid(payload))
);
CREATE TABLE IF NOT EXISTS coach_attempts (
    skill TEXT NOT NULL, revision INTEGER NOT NULL, request_id TEXT UNIQUE NOT NULL,
    request TEXT NOT NULL, receipt TEXT NOT NULL, journal_id TEXT UNIQUE NOT NULL REFERENCES journal_entries(id),
    PRIMARY KEY(skill,revision)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS broker_exercises (
    id TEXT PRIMARY KEY, request TEXT NOT NULL, digest TEXT NOT NULL, created TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS execution_study_trade ON execution_studies(json_extract(configuration,'$.run'),json_extract(configuration,'$.seq'));
CREATE TABLE IF NOT EXISTS learning_attempts (
    lesson_id TEXT PRIMARY KEY,
    choice TEXT NOT NULL CHECK(choice IN ('confirmed','not_yet')),
    hypothesis TEXT NOT NULL CHECK(length(hypothesis) BETWEEN 10 AND 1000),
    journal_id TEXT NOT NULL UNIQUE REFERENCES journal_entries(id),
    submitted_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    state TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_timeline ON trade_events(trade_id,sequence);
CREATE INDEX IF NOT EXISTS idx_plans_trade ON plan_versions(trade_id,version DESC);
CREATE INDEX IF NOT EXISTS idx_trades_time ON trades(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_datasets_lookup ON datasets(provider,symbol,kind,timeframe);
CREATE INDEX IF NOT EXISTS idx_fills_symbol ON imported_fills(symbol);
CREATE INDEX IF NOT EXISTS idx_journal_time ON journal_entries(created_at DESC);
CREATE TABLE IF NOT EXISTS broker_heartbeats (
    observed_ms INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    feed_id TEXT,
    connection TEXT NOT NULL CHECK(connection IN ('CONNECTED','DISCONNECTED','UNKNOWN')),
    quote_ms INTEGER,
    reason TEXT
);
CREATE INDEX IF NOT EXISTS broker_heartbeat_series ON broker_heartbeats(symbol,observed_ms);
CREATE INDEX IF NOT EXISTS broker_heartbeat_retention ON broker_heartbeats(observed_ms);
CREATE TABLE IF NOT EXISTS quote_recordings (
    id TEXT PRIMARY KEY,
    symbols TEXT NOT NULL CHECK(json_valid(symbols)),
    interval_seconds INTEGER NOT NULL,
    started_ms INTEGER NOT NULL,
    deadline_ms INTEGER NOT NULL,
    heartbeat_ms INTEGER NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('RUNNING','STOPPED','COMPLETE','INTERRUPTED','FAILED')),
    reason TEXT,
    ended_ms INTEGER,
    feed_id TEXT,
    samples INTEGER NOT NULL DEFAULT 0,
    unavailable INTEGER NOT NULL DEFAULT 0,
    missed_polls INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS quote_recording_owner ON quote_recordings(state) WHERE state='RUNNING';
CREATE TABLE IF NOT EXISTS tick_runs (
    recording_id TEXT PRIMARY KEY REFERENCES quote_recordings(id),
    parent_id TEXT UNIQUE REFERENCES tick_runs(recording_id),
    from_ms INTEGER NOT NULL, until_ms INTEGER NOT NULL, cursor_ms INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, retries INTEGER NOT NULL DEFAULT 0,
    recovered_windows INTEGER NOT NULL DEFAULT 0, duplicates INTEGER NOT NULL DEFAULT 0,
    empty_reads INTEGER NOT NULL DEFAULT 0, last_error TEXT,
    CHECK(from_ms<until_ms AND cursor_ms BETWEEN from_ms AND until_ms)
);
CREATE TABLE IF NOT EXISTS forward_runs (
    id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, recording TEXT NOT NULL REFERENCES tick_runs(recording_id),
    mode TEXT NOT NULL, spec TEXT NOT NULL, root TEXT NOT NULL, created TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS forward_once ON forward_runs(recording) WHERE mode='FORWARD';
CREATE TABLE IF NOT EXISTS forward_heads (
    run TEXT PRIMARY KEY REFERENCES forward_runs(id), revision INTEGER NOT NULL, status TEXT NOT NULL,
    state TEXT NOT NULL, digest TEXT NOT NULL, chain TEXT NOT NULL, updated INTEGER NOT NULL, error TEXT
);
CREATE INDEX IF NOT EXISTS forward_active ON forward_heads(status,updated);
CREATE TABLE IF NOT EXISTS forward_steps (
    run TEXT NOT NULL REFERENCES forward_runs(id), revision INTEGER NOT NULL,
    request_id TEXT, instruction TEXT NOT NULL, source_hash TEXT NOT NULL, digest TEXT NOT NULL,
    chain TEXT NOT NULL, PRIMARY KEY(run,revision), UNIQUE(run,request_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS forward_events (
    run TEXT NOT NULL, seq INTEGER NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(run,seq), FOREIGN KEY(run,revision) REFERENCES forward_steps(run,revision)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS forward_lessons (
    run TEXT NOT NULL, seq INTEGER NOT NULL, revision INTEGER NOT NULL,
    journal_id TEXT NOT NULL UNIQUE REFERENCES journal_entries(id), payload TEXT NOT NULL,
    PRIMARY KEY(run,seq,revision), FOREIGN KEY(run,seq) REFERENCES forward_events(run,seq)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS paper_sessions (
    id TEXT PRIMARY KEY, command_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL,
    config TEXT NOT NULL, manifest TEXT NOT NULL, versions TEXT NOT NULL, root TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_blocks (
    session TEXT NOT NULL REFERENCES paper_sessions(id), minute INTEGER NOT NULL, payload BLOB NOT NULL,
    PRIMARY KEY(session,minute)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS paper_progress (
    session TEXT PRIMARY KEY REFERENCES paper_sessions(id), revision INTEGER NOT NULL, status TEXT NOT NULL,
    payload TEXT NOT NULL, digest TEXT NOT NULL, chain TEXT NOT NULL, updated INTEGER NOT NULL, error TEXT
);
CREATE INDEX IF NOT EXISTS paper_queue ON paper_progress(status,updated);
CREATE TABLE IF NOT EXISTS paper_commands (
    session TEXT NOT NULL REFERENCES paper_sessions(id), revision INTEGER NOT NULL, command_id TEXT NOT NULL,
    payload TEXT NOT NULL, chain TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(session,revision), UNIQUE(session,command_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS paper_events (
    session TEXT NOT NULL REFERENCES paper_sessions(id), seq INTEGER NOT NULL, revision INTEGER NOT NULL,
    kind TEXT NOT NULL, payload TEXT NOT NULL, journal_id TEXT REFERENCES journal_entries(id),
    PRIMARY KEY(session,seq), FOREIGN KEY(session,revision) REFERENCES paper_commands(session,revision)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS paper_event_kind ON paper_events(session,kind,seq);
CREATE TABLE IF NOT EXISTS automation_policies (
    revision INTEGER PRIMARY KEY, version_id TEXT NOT NULL REFERENCES strategy_versions(version_id),
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)), london INTEGER NOT NULL CHECK(london IN (0,1)),
    feed_id TEXT NOT NULL, symbols TEXT NOT NULL CHECK(json_valid(symbols)), saved_ms INTEGER NOT NULL, policy TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS automation_runs (
    id INTEGER PRIMARY KEY, recording_id TEXT NOT NULL REFERENCES tick_runs(recording_id),
    version_id TEXT NOT NULL REFERENCES strategy_versions(version_id), feed_id TEXT NOT NULL,
    london INTEGER NOT NULL CHECK(london IN (0,1)), origin TEXT NOT NULL CHECK(origin IN ('MONITOR','SCAN')),
    policy TEXT NOT NULL, revision INTEGER REFERENCES automation_policies(revision),
    status TEXT NOT NULL CHECK(status IN ('RUNNING','PAUSED','COMPLETE','STOPPED','ERROR','BLOCKED')),
    processed_ms INTEGER NOT NULL, last_attempt INTEGER NOT NULL DEFAULT 0, last_position INTEGER NOT NULL DEFAULT 0,
    generation INTEGER NOT NULL DEFAULT 0, rearm_at INTEGER, last_gap INTEGER, reason TEXT,
    created_ms INTEGER NOT NULL, updated_ms INTEGER NOT NULL,
    retries INTEGER NOT NULL DEFAULT 0, duplicate_starts INTEGER NOT NULL DEFAULT 0,
    UNIQUE(recording_id,version_id,london,origin,policy)
);
CREATE INDEX IF NOT EXISTS automation_queue ON automation_runs(status,updated_ms,id);
CREATE TABLE IF NOT EXISTS automation_minutes (
    run_id INTEGER NOT NULL REFERENCES automation_runs(id), symbol TEXT NOT NULL, minute INTEGER NOT NULL,
    payload TEXT NOT NULL CHECK(json_valid(payload)), PRIMARY KEY(run_id,symbol,minute)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS automation_decisions (
    id TEXT PRIMARY KEY, recording_id TEXT NOT NULL REFERENCES tick_runs(recording_id),
    version_id TEXT NOT NULL REFERENCES strategy_versions(version_id), feed_id TEXT NOT NULL,
    closed_ms INTEGER NOT NULL, attempt INTEGER NOT NULL, position INTEGER NOT NULL,
    end_ms INTEGER NOT NULL, committed_ms INTEGER NOT NULL, state TEXT NOT NULL, reason TEXT NOT NULL,
    payload TEXT NOT NULL CHECK(json_valid(payload)),
    FOREIGN KEY(recording_id,attempt) REFERENCES tick_windows(recording_id,attempt)
);
CREATE TABLE IF NOT EXISTS automation_steps (
    run_id INTEGER NOT NULL REFERENCES automation_runs(id), closed_ms INTEGER NOT NULL,
    decision_id TEXT NOT NULL REFERENCES automation_decisions(id), published_ms INTEGER NOT NULL,
    elapsed_ms INTEGER NOT NULL, PRIMARY KEY(run_id,closed_ms)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS automation_decision_runs ON automation_steps(decision_id);
CREATE TABLE IF NOT EXISTS automation_resolutions (
    decision_id TEXT PRIMARY KEY REFERENCES automation_decisions(id),
    kind TEXT NOT NULL CHECK(kind IN ('PLAN','PASS')), trade_id TEXT UNIQUE REFERENCES trades(id),
    note TEXT NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recording_watches (
    revision INTEGER PRIMARY KEY, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    rules TEXT NOT NULL CHECK(json_valid(rules)), saved_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS recording_watch_runs (
    id INTEGER PRIMARY KEY, recording_id TEXT NOT NULL REFERENCES tick_runs(recording_id),
    revision INTEGER NOT NULL REFERENCES recording_watches(revision),
    origin TEXT NOT NULL CHECK(origin IN ('CAPTURE','SCAN')),
    processed_ms INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN ('PENDING','COMPLETE','ERROR')),
    evaluated INTEGER NOT NULL DEFAULT 0, skipped INTEGER NOT NULL DEFAULT 0,
    last_attempt INTEGER NOT NULL DEFAULT 0, last_position INTEGER NOT NULL DEFAULT 0,
    UNIQUE(recording_id,revision)
);
CREATE INDEX IF NOT EXISTS recording_watch_pending ON recording_watch_runs(state,origin,id);
CREATE TABLE IF NOT EXISTS recording_alerts (
    id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES recording_watch_runs(id),
    rule_index INTEGER NOT NULL, symbol TEXT NOT NULL, direction TEXT NOT NULL CHECK(direction IN ('UP','DOWN')),
    closed_ms INTEGER NOT NULL, detected_ms INTEGER NOT NULL, attempt INTEGER NOT NULL,
    position INTEGER NOT NULL, end_ms INTEGER NOT NULL, committed_ms INTEGER NOT NULL,
    evidence TEXT NOT NULL CHECK(json_valid(evidence)),
    UNIQUE(run_id,closed_ms,rule_index,symbol)
);
CREATE INDEX IF NOT EXISTS recording_alert_symbol ON recording_alerts(symbol,id);
CREATE TABLE IF NOT EXISTS recording_alert_reviews (
    alert_id INTEGER NOT NULL REFERENCES recording_alerts(id), revision INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('NEW','REVIEWED','DISMISSED')),
    note TEXT NOT NULL, reviewed_ms INTEGER NOT NULL,
    PRIMARY KEY(alert_id,revision)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS recording_archives (
    recording_id TEXT PRIMARY KEY REFERENCES tick_runs(recording_id),
    sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, archived_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS recording_schedule (
    id INTEGER PRIMARY KEY CHECK(id=1), settings TEXT NOT NULL CHECK(json_valid(settings)),
    revision INTEGER NOT NULL, saved_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS recording_occurrences (
    due_ms INTEGER PRIMARY KEY, revision INTEGER NOT NULL, status TEXT NOT NULL,
    recording_id TEXT REFERENCES tick_runs(recording_id)
);
CREATE TABLE IF NOT EXISTS ops_policies (
    revision INTEGER PRIMARY KEY, profile TEXT NOT NULL, saved_ms INTEGER NOT NULL,
    recovery INTEGER NOT NULL CHECK(recovery IN (0,1)), backup_utc TEXT,
    template TEXT REFERENCES forward_runs(id)
);
CREATE TABLE IF NOT EXISTS ops_captures (
    recording TEXT PRIMARY KEY REFERENCES tick_runs(recording_id),
    revision INTEGER NOT NULL REFERENCES ops_policies(revision), depth INTEGER NOT NULL CHECK(depth BETWEEN 0 AND 3)
);
CREATE INDEX IF NOT EXISTS ops_captures_revision ON ops_captures(revision,depth);
CREATE TABLE IF NOT EXISTS ops_starts (
    recording TEXT PRIMARY KEY REFERENCES ops_captures(recording), run TEXT UNIQUE REFERENCES forward_runs(id),
    reason TEXT, at_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS ops_backups (
    day TEXT PRIMARY KEY, revision INTEGER NOT NULL REFERENCES ops_policies(revision),
    status TEXT NOT NULL CHECK(status IN ('RUNNING','VERIFIED','FAILED')), attempts INTEGER NOT NULL,
    token TEXT NOT NULL, updated_ms INTEGER NOT NULL, files INTEGER, detail TEXT
);
CREATE TABLE IF NOT EXISTS recording_rollups (
    recording_id TEXT PRIMARY KEY REFERENCES tick_runs(recording_id),
    samples INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS recording_minutes (
    recording_id TEXT NOT NULL REFERENCES tick_runs(recording_id),
    symbol TEXT NOT NULL, minute INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)),
    PRIMARY KEY(recording_id,symbol,minute)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS tick_windows (
    recording_id TEXT NOT NULL REFERENCES tick_runs(recording_id),
    attempt INTEGER NOT NULL, from_ms INTEGER NOT NULL, cursor_ms INTEGER NOT NULL,
    until_ms INTEGER NOT NULL, committed_ms INTEGER NOT NULL,
    status TEXT NOT NULL, added INTEGER NOT NULL, duplicates INTEGER NOT NULL,
    empty_symbols TEXT NOT NULL CHECK(json_valid(empty_symbols)),
    PRIMARY KEY(recording_id,attempt)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS recording_breakouts (
    recording_id TEXT NOT NULL, attempt INTEGER NOT NULL, symbol TEXT NOT NULL,
    closed_ms INTEGER NOT NULL, detected_ms INTEGER NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('ABOVE','BELOW')),
    price REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL,
    PRIMARY KEY(recording_id,closed_ms,symbol),
    FOREIGN KEY(recording_id,attempt) REFERENCES tick_windows(recording_id,attempt)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS tick_window_audit (
    recording_id TEXT NOT NULL, attempt INTEGER NOT NULL,
    requested_until_ms INTEGER NOT NULL, subdivisions INTEGER NOT NULL,
    returned_rows INTEGER NOT NULL, rejected_rows INTEGER NOT NULL,
    late_count INTEGER NOT NULL, remaining_ms INTEGER NOT NULL,
    PRIMARY KEY(recording_id,attempt),
    FOREIGN KEY(recording_id,attempt) REFERENCES tick_windows(recording_id,attempt)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS recorded_ticks (
    recording_id TEXT NOT NULL, sequence INTEGER NOT NULL, attempt INTEGER NOT NULL,
    symbol TEXT NOT NULL, market_utc_ms INTEGER NOT NULL, broker_ms INTEGER NOT NULL,
    received_utc_ms INTEGER NOT NULL, ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    bid REAL NOT NULL CHECK(bid>0), ask REAL NOT NULL CHECK(ask>=bid),
    last REAL NOT NULL, volume INTEGER NOT NULL, volume_real REAL NOT NULL, flags INTEGER NOT NULL,
    late INTEGER NOT NULL CHECK(late IN (0,1)),
    PRIMARY KEY(recording_id,sequence),
    UNIQUE(recording_id,symbol,market_utc_ms,ordinal),
    FOREIGN KEY(recording_id,attempt) REFERENCES tick_windows(recording_id,attempt)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS quote_samples (
    recording_id TEXT NOT NULL REFERENCES quote_recordings(id),
    sequence INTEGER NOT NULL CHECK(sequence > 0),
    symbol TEXT NOT NULL,
    received_utc_ms INTEGER NOT NULL,
    broker_ms INTEGER,
    market_utc_ms INTEGER,
    bid REAL,
    ask REAL,
    quality TEXT NOT NULL CHECK(quality IN ('CURRENT','STALE','CLOCK_UNKNOWN','UNAVAILABLE')),
    CHECK((quality='UNAVAILABLE' AND bid IS NULL AND ask IS NULL AND broker_ms IS NULL AND market_utc_ms IS NULL)
       OR (quality!='UNAVAILABLE' AND bid IS NOT NULL AND ask IS NOT NULL AND bid>0 AND ask>=bid
           AND broker_ms IS NOT NULL AND (market_utc_ms IS NULL)=(quality='CLOCK_UNKNOWN'))),
    PRIMARY KEY(recording_id,sequence)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS arrival_sessions (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    policy TEXT NOT NULL,
    started_ms INTEGER NOT NULL,
    calendar TEXT NOT NULL CHECK(json_valid(calendar))
);
CREATE TABLE IF NOT EXISTS arrival_leases (
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    session_id TEXT NOT NULL REFERENCES arrival_sessions(id),
    expires_ms INTEGER NOT NULL,
    PRIMARY KEY(symbol,timeframe)
);
CREATE TABLE IF NOT EXISTS arrival_observations (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES arrival_sessions(id),
    provider TEXT NOT NULL,
    feed_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    price_basis TEXT NOT NULL,
    candle_open INTEGER NOT NULL,
    nominal_close INTEGER NOT NULL,
    observed_ms INTEGER NOT NULL,
    elapsed_ms INTEGER NOT NULL,
    content TEXT NOT NULL CHECK(json_valid(content)),
    fingerprint TEXT NOT NULL,
    previous_sequence INTEGER REFERENCES arrival_observations(sequence),
    recovery INTEGER NOT NULL CHECK(recovery IN (0,1))
);
CREATE INDEX IF NOT EXISTS arrival_scope ON arrival_observations(
    provider,feed_id,symbol,timeframe,price_basis,candle_open,sequence);
CREATE TABLE IF NOT EXISTS arrival_receipts (
    sequence INTEGER PRIMARY KEY REFERENCES arrival_observations(sequence),
    persisted_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS arrival_publications (
    sequence INTEGER PRIMARY KEY REFERENCES arrival_receipts(sequence),
    receipt_committed_by_ms INTEGER NOT NULL CHECK(receipt_committed_by_ms >= 0),
    witness_session_id TEXT NOT NULL REFERENCES arrival_sessions(id)
);
CREATE TABLE IF NOT EXISTS arrival_manifests (
    id TEXT PRIMARY KEY,
    payload TEXT NOT NULL CHECK(json_valid(payload))
);
CREATE TABLE IF NOT EXISTS arrival_partitions (
    dataset_id TEXT PRIMARY KEY REFERENCES datasets(id),
    sha256 TEXT NOT NULL,
    policy TEXT NOT NULL,
    scope TEXT NOT NULL CHECK(json_valid(scope)),
    sessions TEXT NOT NULL CHECK(json_valid(sessions))
);
CREATE TABLE IF NOT EXISTS lab_studies (
    id TEXT PRIMARY KEY, spec TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lab_jobs (
    study TEXT PRIMARY KEY REFERENCES lab_studies(id), revision INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('RUNNING','PAUSED','CANCELLED','FAILED','COMPLETE')),
    updated_ms INTEGER NOT NULL, error TEXT, current_window INTEGER, candidate TEXT, lease_ms INTEGER
);
CREATE INDEX IF NOT EXISTS lab_queue ON lab_jobs(status,updated_ms);
CREATE TABLE IF NOT EXISTS lab_trials (
    study TEXT NOT NULL REFERENCES lab_studies(id), idx INTEGER NOT NULL, candidate TEXT NOT NULL,
    payload TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(study,idx,candidate)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS lab_reports (
    study TEXT PRIMARY KEY REFERENCES lab_studies(id), payload TEXT NOT NULL, digest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lab_lessons (
    study TEXT NOT NULL REFERENCES lab_reports(study), subject TEXT NOT NULL, revision INTEGER NOT NULL,
    journal_id TEXT NOT NULL UNIQUE REFERENCES journal_entries(id), payload TEXT NOT NULL,
    PRIMARY KEY(study,subject,revision)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS lab_watches (
    revision INTEGER PRIMARY KEY, config TEXT NOT NULL, after_session INTEGER NOT NULL, created_at TEXT NOT NULL, daily_utc TEXT
);
CREATE TABLE IF NOT EXISTS lab_occurrences (
    revision INTEGER NOT NULL REFERENCES lab_watches(revision), session TEXT NOT NULL REFERENCES paper_sessions(id),
    study TEXT REFERENCES lab_studies(id), error TEXT, PRIMARY KEY(revision,session)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS lab_notices (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, reference TEXT NOT NULL, message TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS lab_ack (
    id INTEGER PRIMARY KEY REFERENCES lab_notices(id), acknowledged TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS notify_paper_event AFTER INSERT ON paper_events
    WHEN NEW.kind IN ('HALT','CLOSE','REJECT')
    BEGIN
        INSERT INTO lab_notices(kind,reference,message) VALUES('PAPER',NEW.session,
            NEW.kind || ' · ' || coalesce(json_extract(NEW.payload,'$.symbol'),'Account') || ' · ' ||
            coalesce(json_extract(NEW.payload,'$.reason'),'') || ' · #' || NEW.seq);
    END;
CREATE TRIGGER IF NOT EXISTS notify_recording_event AFTER INSERT ON recording_alerts
    BEGIN
        INSERT INTO lab_notices(kind,reference,message) VALUES('RECORDING',CAST(NEW.id AS TEXT),
          NEW.symbol || ' · ' || NEW.direction || ' · recording alert #' || NEW.id);
    END;
'''

IMMUTABLE_TABLES = ['strategy_plan_origins','ai_review_integrity','recorded_package_sources','statement_versions','statement_traces','statement_reports','month_replay_manifests','month_replay_steps','decision_review_steps','plan_paper_events','plan_versions', 'trade_events', 'ai_packages', 'ai_reviews', 'ai_review_originals', 'ai_review_decisions', 'imported_fills', 'journal_entries', 'smt_event_history', 'smt_source_corrections', 'smt_alerts', 'journal_signal_links', 'chart_drawing_versions', 'backtest_runs', 'replay_sessions', 'chart_snapshots', 'journal_entry_context']
IMMUTABLE_TABLES += ["ai_review_submissions"]
IMMUTABLE_TABLES += ["chart_exercises", "execution_studies", "coach_attempts", "broker_exercises"]
IMMUTABLE_TABLES += ["ops_policies", "ops_captures", "ops_starts"]
IMMUTABLE_TABLES += ["forward_runs", "forward_steps", "forward_events", "forward_lessons"]
IMMUTABLE_TABLES += ["lab_studies","lab_trials","lab_reports","lab_lessons","lab_watches","lab_occurrences","lab_notices","lab_ack"]
IMMUTABLE_TABLES += ["midnight_quality_runs","midnight_quality_windows","midnight_quality_decisions"]
IMMUTABLE_TABLES += ["midnight_learning_runs","midnight_observations","midnight_outcomes"]
IMMUTABLE_TABLES += ["paper_sessions", "paper_blocks", "paper_commands", "paper_events"]
IMMUTABLE_TABLES += ["automation_policies", "automation_minutes", "automation_decisions",
                     "automation_steps", "automation_resolutions"]
IMMUTABLE_TABLES += ["recording_watches", "recording_alerts", "recording_alert_reviews"]
IMMUTABLE_TABLES += ["recording_breakouts", "recording_archives", "recording_occurrences", "tick_window_audit", "tick_windows", "recorded_ticks", "quote_samples", "replay_confluence_receipts", "learning_attempts", "arrival_sessions", "arrival_observations", "arrival_receipts",
                     "arrival_publications", "arrival_manifests", "arrival_partitions", "historical_imports", "historical_bi5_sources", "recorded_strategy_checkpoints", "strategy_versions", "strategy_evaluations", "strategy_decisions", "strategy_midnight_runs"]


REQUIRED_PG_TABLES = (
    "desk_report",
    "desk_policy",
    "ai_packages",
    "ai_review_originals",
    "ai_review_integrity",
    "market_hours",
    "cash_revision",
    "cash_conflict",
    "cash_resolution",
    "recorded_package_sources",
)


class _TrackingCursor(sqlite3.Cursor):
    def execute(self, sql, parameters=()):
        result = super().execute(sql, parameters)
        self.connection._track_sql(sql)
        return result

    def executemany(self, sql, seq_of_parameters):
        result = super().executemany(sql, seq_of_parameters)
        self.connection._track_sql(sql)
        return result


_SQL_TOKEN_RE = re.compile(
    r"('(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"|`(?:``|[^`])*`|\[[^\]]*\]|--[^\n]*|/\*[\s\S]*?\*/|[(),]|[A-Za-z_][A-Za-z0-9_]*)"
)


def _leading_keywords(sql, count=2):
    keywords = []
    for match in _SQL_TOKEN_RE.finditer(sql):
        tok = match.group(0)
        if tok.startswith(("--", "/*")):
            continue
        keywords.append(tok.upper())
        if len(keywords) >= count:
            break
    return keywords


def _top_level_cte_verb(sql):
    """Return the main statement verb following a WITH clause, or None."""
    state = "WAIT_AS"
    depth = 0
    for match in _SQL_TOKEN_RE.finditer(sql):
        tok = match.group(0)
        if tok.startswith(("--", "/*", "'", '"', "`", "[")):
            continue
        if tok == "(":
            depth += 1
            if state == "WAIT_BODY":
                state = "IN_BODY"
            continue
        if tok == ")":
            depth = max(0, depth - 1)
            if state == "IN_BODY" and depth == 0:
                state = "AFTER_BODY"
            continue
        if depth != 0:
            continue
        upper = tok.upper()
        if state == "WAIT_AS":
            if upper == "AS":
                state = "WAIT_BODY"
        elif state == "WAIT_BODY":
            if upper in ("NOT", "MATERIALIZED"):
                continue
            return None
        elif state == "AFTER_BODY":
            if tok == ",":
                state = "WAIT_AS"
            else:
                return upper
    return None


class _TrackingConnection(sqlite3.Connection):
    """SQLite connection tracking whether the active transaction holds writer ownership."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.locked = False

    def _track_sql(self, sql):
        parts = _leading_keywords(sql)
        if not parts:
            return
        first = parts[0]
        second = parts[1] if len(parts) > 1 else ""
        if first == "BEGIN":
            self.locked = second in ("IMMEDIATE", "EXCLUSIVE")
        elif first in ("COMMIT", "END") or (first == "ROLLBACK" and second != "TO"):
            self.locked = False
        elif first == "RELEASE":
            if not self.in_transaction:
                self.locked = False
        elif first in ("INSERT", "UPDATE", "DELETE", "REPLACE"):
            self.locked = self.in_transaction
        elif first == "WITH":
            verb = _top_level_cte_verb(sql)
            if verb in ("INSERT", "UPDATE", "DELETE", "REPLACE"):
                self.locked = self.in_transaction

    def cursor(self, factory=_TrackingCursor):
        return super().cursor(factory)

    def execute(self, sql, parameters=()):
        result = super().execute(sql, parameters)
        self._track_sql(sql)
        return result

    def executemany(self, sql, seq_of_parameters):
        result = super().executemany(sql, seq_of_parameters)
        self._track_sql(sql)
        return result

    def executescript(self, sql_script):
        result = super().executescript(sql_script)
        self.locked = False
        return result

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            if not self.in_transaction:
                self.locked = False

    def commit(self):
        result = super().commit()
        self.locked = False
        return result

    def rollback(self):
        result = super().rollback()
        self.locked = False
        return result


def check_pg_schema(conn):
    """Verify key PostgreSQL research relations exist (tables, partitioned tables, views).

    Real database/permission errors propagate so startup fails closed.
    """
    pg = getattr(conn, "pg", None)
    if pg is None:
        return []
    rows = pg.execute(
        """SELECT c.relname FROM pg_class c
           JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = 'research' AND c.relkind IN ('r', 'p', 'v', 'm')"""
    ).fetchall()
    present = {row[0] for row in rows}
    return sorted(name for name in REQUIRED_PG_TABLES if name not in present)


def connect():
    from tradeforge.postgres import active
    from .smt_clock import paired_instant, knowledge_time
    if active(DATABASE, "research"):
        from tradeforge.pg_research import Research
        db = Research(DATABASE)
        db.create_function("smt_knowledge_time", 6, knowledge_time, deterministic=True)
        db.create_function("smt_paired_instant", 3, paired_instant, deterministic=True)
        return db
    db = sqlite3.connect(str(DATABASE), timeout=10, check_same_thread=False, factory=_TrackingConnection)
    db.create_function("smt_knowledge_time", 6, knowledge_time, deterministic=True)
    db.create_function("smt_paired_instant", 3, paired_instant, deterministic=True)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA busy_timeout=10000')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('PRAGMA foreign_keys=ON')
        # REPLACE deletes conflicting rows internally. Fire the same immutable
        # evidence guards as an explicit DELETE on managed SQLite connections.
        db.execute('PRAGMA recursive_triggers=ON')
        return db
    except BaseException:
        # The transaction context manager has not acquired this handle yet.
        db.close()
        raise


@contextmanager
def transaction():
    conn = connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def upgrade_package_subject(db):
    # Rebuild only the package parent. Child FK definitions and IDs stay intact.
    if any(r["name"] == "trade_id" and not r["notnull"] for r in db.execute("PRAGMA table_info(ai_packages)")):
        return
    db.execute("PRAGMA foreign_keys=OFF")
    try:
        db.execute("BEGIN IMMEDIATE")
        if not any(r["name"] == "trade_id" and not r["notnull"] for r in db.execute("PRAGMA table_info(ai_packages)")):
            start = SCHEMA.index("CREATE TABLE IF NOT EXISTS ai_packages")
            ddl = SCHEMA[start:SCHEMA.index(";",start)]
            db.execute(ddl.replace("IF NOT EXISTS ai_packages", "ai_packages_new"))
            cols = "id,trade_id,plan_version,knowledge_cutoff,location,sha256,created_at"
            db.execute(f"INSERT INTO ai_packages_new({cols}) SELECT {cols} FROM ai_packages")
            db.execute("DROP TABLE ai_packages")
            db.execute("ALTER TABLE ai_packages_new RENAME TO ai_packages")
            for op in ("UPDATE", "DELETE"):
                db.execute(f"CREATE TRIGGER protect_ai_packages_{op.lower()} BEFORE {op} ON ai_packages "
                           "BEGIN SELECT RAISE(ABORT,'immutable record'); END")
            tables = ["ai_packages", "ai_reviews"]
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='recorded_package_sources'"
            ).fetchone():
                tables.append("recorded_package_sources")
            for table in tables:
                if db.execute(f"PRAGMA foreign_key_check({table})").fetchone():
                    raise RuntimeError("Package migration found an invalid evidence reference")
        db.commit()
    finally:
        db.rollback()
        db.execute("PRAGMA foreign_keys=ON")


def upgrade_trade_symbols(db):
    """Widen the parent CHECK while keeping existing trade IDs and child references."""
    def current():
        sql = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='trades'").fetchone()[0]
        return "'AUDUSD'" in sql

    if current():
        return
    db.execute("PRAGMA foreign_keys=OFF")
    try:
        db.execute("BEGIN IMMEDIATE")
        if not current():
            start = SCHEMA.index("CREATE TABLE IF NOT EXISTS trades (")
            ddl = SCHEMA[start:SCHEMA.index(";", start)]
            db.execute(ddl.replace("IF NOT EXISTS trades", "trades_new"))
            columns = "id,symbol,direction,status,created_at,updated_at"
            db.execute(f"INSERT INTO trades_new({columns}) SELECT {columns} FROM trades")
            db.execute("DROP TABLE trades")
            db.execute("ALTER TABLE trades_new RENAME TO trades")
            db.execute("CREATE INDEX idx_trades_time ON trades(created_at DESC)")
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("Trade symbol upgrade found an invalid reference")
        db.commit()
    finally:
        db.rollback()
        db.execute("PRAGMA foreign_keys=ON")


def initialize():
    from tradeforge.postgres import active
    if active(DATABASE, "research"):
        # Schema installation belongs to the migration role.
        from .review_integrity import backfill
        from .markets import disputes
        with transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            missing = check_pg_schema(db)
            if missing:
                raise RuntimeError(
                    "PostgreSQL research schema missing required tables: " + ", ".join(missing)
                )
            disputes.migrate(db)
            backfill(db)
        return
    with transaction() as db:
        initialize_sqlite(db)


def initialize_sqlite(db):
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=FULL')
    db.executescript(SCHEMA)
    from .markets import store as markets_store
    markets_store.install(db)
    # Index desk_report(kind) so latest-by-rowid lookups avoid sorting on created.
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_report'").fetchone():
        db.execute("CREATE INDEX IF NOT EXISTS desk_report_kind_lookup ON desk_report(kind)")
    upgrade_trade_symbols(db)
    upgrade_package_subject(db)
    from .historical_strategy_store import install
    install(db)
    for table in IMMUTABLE_TABLES:
        for op in ('UPDATE','DELETE'):
            name = f'protect_{table}_{op.lower()}'
            db.execute(f'''CREATE TRIGGER IF NOT EXISTS {name}
                BEFORE {op} ON {table} BEGIN
                SELECT RAISE(ABORT,'immutable record'); END''')

    from .review_integrity import backfill
    backfill(db)


def rows(query: str, args: tuple=()) -> list[dict]:
    with transaction() as db:
        return [dict(r) for r in db.execute(query, args).fetchall()]


def one(query: str, args: tuple=()) -> dict | None:
    with transaction() as db:
        r = db.execute(query, args).fetchone()
        return dict(r) if r is not None else None
