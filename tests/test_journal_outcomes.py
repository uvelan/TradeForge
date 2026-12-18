"""No connected profiles. Compare source registrations with the offline catalog."""
import ast

import pytest

from scripts.journal_inventory import backend
from scripts.journal_outcomes import guard_messages, notices, reason_codes


@pytest.fixture(scope="module")
def methods():
    return {row["id"]: row for row in backend()}


def test_legacy_outcome_ids_survive_expanded_discovery(methods):
    original = {
        "strategy_evaluator": """
            BOUND_FAMILY_TERMINAL BOUND_FAMILY_UNAVAILABLE CANDIDATE_LIMIT_EXCEEDED CANONICAL_EVIDENCE
            EVIDENCE_WINDOW_STALE EXACT_EVIDENCE_INELIGIBLE PRODUCER_COVERAGE_GAP
            REQUIRED_SOURCE_COVERAGE_UNKNOWN SMT_ABSENCE_NOT_ESTABLISHED""",
        "portfolio_engine": """
            CANCEL COMPLETE DAILY_LOSS DECISION DRAWDOWN ENTRY EXIT_REQUEST HALT MANUAL MARGIN OPERATOR
            PROTECT PROTECT_REQUEST REJECT SESSION_END STOP_LOSS SUBMIT TAKE_PROFIT TIME_EXIT UTC_DAY""",
        "forward_engine": "DRIFT QUOTE_GAP RUNNING",
        "markets.forward": "EXPIRED PEER_UNAVAILABLE STALE_OR_PEER_MISALIGNED TRANSPORT_CHANGE",
        "markets.portfolio": """
            BASE_SIGNAL BUDGET DEPTH ENTRY FILTER GAP GATE_DATA_MISSING INSUFFICIENT_DATA INVALIDATED
            OPENING_MISSING PEER_MISALIGNED SIDE_OR_VWAP SIGNAL STRUCTURE VOLUME WARMUP""",
    }
    for source, codes in original.items():
        for code in codes.split():
            assert methods[f"outcome.{source}.{code.lower()}"]["label"] == code


def test_registered_alert_kinds_and_event_filters(methods):
    assert {key.split(".")[-1] for key in methods if key.startswith("alert.notice.")} == {
        "paper", "recording", "forward", "study", "skipped", "operations"}
    assert methods["alert.notice.paper"]["settings"]["events"] == ["CLOSE", "HALT", "REJECT"]
    assert methods["alert.notice.forward"]["settings"] == {
        "producers": ["forward_routes", "forward_store"],
        "events": ["CLOSE", "COMPLETE", "DRIFT", "ENTRY", "HALT", "INTERRUPTED", "REJECT", "UNPRICED"]}
    assert methods["alert.event.forward.reject"]["source"].endswith("forward_store.py")
    assert methods["alert.event.paper.reject"]["source"].endswith("db.py")
    assert {key for key in methods if key.startswith("alert.price.")} == {"alert.price.above", "alert.price.below"}
    for key in ("smt_confirmed", "midpoint_gap", "deterioration", "daily_crossing"):
        assert methods["alert." + key]["settings"]["discovery"] == "curated"


def test_added_notice_detected_without_reading_a_database(tmp_path):
    (tmp_path / "engine.py").write_text("""
if record["kind"] in {"NEW_EVENT", "ANOTHER_EVENT"}:
    store.notify(conn, "NEW_KIND", key, "NOT_A_KIND")
if scope["symbol"] in {"EURUSD"}:
    notify(conn, "NEW_KIND", key, text)
notify(conn, dynamic_kind, key, "ANOTHER_MESSAGE")
""", encoding="utf8")
    sql = """CREATE TRIGGER example AFTER INSERT ON sample
             WHEN NEW.kind IN ('TRIGGER_EVENT')
             BEGIN INSERT INTO lab_notices(kind,reference,message) VALUES('SQL_KIND',NEW.id,'IGNORED'); END;"""
    assert list(notices(tmp_path, sql)) == [
        ("NEW_KIND", ["engine"], {"ANOTHER_EVENT": "engine", "NEW_EVENT": "engine"}),
        ("SQL_KIND", ["db"], {"TRIGGER_EVENT": "db"})]


def test_conditional_gate_codes_ignore_predicates_symbols_and_dynamic_text():
    tree = ast.parse("""
trace(case, t, "REJECTED", "MISSING_VOLUME" if kind == "BUY" else "TOO_SMALL")
gates = [("SWEEP", "PASS" if symbol == "EURUSD" else "NO_SWEEP")]
reason = f"PROVIDER_{status}"
reason = provider("NOT_AN_OUTCOME")
""")
    assert reason_codes("midnight_detector", tree) == ["MISSING_VOLUME", "NO_SWEEP", "TOO_SMALL"]
    checks = ast.parse("""
def size(order):
    raise ValueError("Spread cap exceeded")
def unrelated():
    raise ValueError("Do not collect")
""")
    assert guard_messages("portfolio_risk", checks) == ["Spread cap exceeded"]


def test_real_gates_and_messages_are_distinct(methods):
    for code in (
        "strategy_definitions.target_below_minimum", "strategy_evaluator.expiry_coverage_unknown",
        "strategy_evaluator.bound_evidence_stale", "strategy_evidence.dependency_unavailable",
        "strategy_evaluation_routes.resource_limit", "strategy_midnight.invalid_midnight_capability",
        "midnight_detector.no_15m_reaction", "midnight_policy.spread_risk",
        "midnight_execution.pair_busy", "midnight_reference.arm_extreme_breached",
        "forward_engine.stale_feed", "markets.studies.risk_blocked", "markets.studies.stop_gap",
        "markets.forward.no_book", "markets.forward.reordered", "markets.forward.late_minute",
    ):
        assert "outcome." + code in methods
    for key, market in (
        ("portfolio_risk.spread_cap_exceeded", "FX"),
        ("markets.tickets.spread_exceeds_the_desk_limit", "FX"),
        ("markets.broker.new_risk_blocked_by_account_state", "India"),
    ):
        item = methods["guard." + key]
        assert item["market"] == market and item["settings"]["kind"] == "validation_message"
    assert not {"BUY", "SELL", "PASS", "EURUSD", "NSE"} & {
        row["label"] for key, row in methods.items() if key.startswith("outcome.")}
