"""Public route compatibility and lesson data checks."""
from __future__ import annotations

from fastapi.routing import APIRoute

from research_backend.app import coach_lessons, main
from research_backend.app.review_integrity import ReviewUploadRoute


EXTRACTED_ROUTES = {
    ("GET", "/api/health"): "health_api_health_get",
    ("GET", "/api/overview"): "overview_api_overview_get",
    ("GET", "/api/market/status"): "market_status_api_market_status_get",
    ("GET", "/api/market/candles"): "market_candles_api_market_candles_get",
    ("GET", "/api/market/quote"): "quote_api_market_quote_get",
    ("GET", "/api/market/mt5/depth"): "broker_depth_api_market_mt5_depth_get",
    ("GET", "/api/market/mt5/symbols"): "broker_symbols_api_market_mt5_symbols_get",
    ("GET", "/api/market/mt5/stream"): "stream_mt5_market_api_market_mt5_stream_get",
    ("GET", "/api/trades"): "trades_api_trades_get",
    ("GET", "/api/midnight-strategy-plan/draft"): "midnight_plan_draft_api_midnight_strategy_plan_draft_get",
    ("POST", "/api/trades"): "create_api_trades_post",
    ("GET", "/api/trades/{uid}"): "detail_api_trades__uid__get",
    ("POST", "/api/trades/{uid}/revisions"): "update_plan_api_trades__uid__revisions_post",
    ("POST", "/api/trades/{uid}/decline"): "no_trade_api_trades__uid__decline_post",
    ("POST", "/api/trades/{uid}/close"): "record_outcome_api_trades__uid__close_post",
    ("POST", "/api/risk/evaluate"): "risk_api_risk_evaluate_post",
    ("GET", "/api/analytics"): "stats_api_analytics_get",
    ("POST", "/api/ai/exports/{uid}"): "create_export_api_ai_exports__uid__post",
    ("GET", "/api/ai/packages"): "list_packages_api_ai_packages_get",
    ("GET", "/api/ai/packages/{pkg}/download"): "download_ai_api_ai_packages__pkg__download_get",
    ("POST", "/api/ai/reviews"): "import_review_api_ai_reviews_post",
    ("GET", "/api/ai/reviews/{review_id}/original"): "download_review_original_api_ai_reviews__review_id__original_get",
    ("GET", "/api/ai/reviews"): "reviews_api_ai_reviews_get",
    ("GET", "/api/journal"): "journal_api_journal_get",
    ("POST", "/api/journal"): "new_journal_api_journal_post",
    ("GET", "/api/journal/trade-decisions"): "journal_trade_decisions_api_journal_trade_decisions_get",
    ("GET", "/api/journal/download"): "journal_download_api_journal_download_get",
    ("GET", "/api/datasets"): "datasets_api_datasets_get",
    ("GET", "/api/datasets/{dataset_id}/coverage"): "dataset_coverage_api_datasets__dataset_id__coverage_get",
    ("POST", "/api/market/import/mt5"): "import_mt5_api_market_import_mt5_post",
    ("POST", "/api/market/import/bi5"): "import_dukascopy_bi5_api_market_import_bi5_post",
    ("POST", "/api/market/import/reviewed"): "import_reviewed_archive_api_market_import_reviewed_post",
    ("POST", "/api/market/import/mt5-deals"): "import_deals_api_market_import_mt5_deals_post",
    ("GET", "/api/market/imported-deals"): "imported_deals_api_market_imported_deals_get",
    ("GET", "/api/backtest"): "backtest_api_backtest_get",
    ("POST", "/api/backtest/runs"): "save_backtest_api_backtest_runs_post",
    ("GET", "/api/backtest/runs"): "backtest_runs_api_backtest_runs_get",
    ("GET", "/api/backtest/runs/{run_id}"): "load_backtest_api_backtest_runs__run_id__get",
    ("GET", "/api/backtest/runs/{run_id}/trades/{trade_index}/quotes"): (
        "run_quotes_api_backtest_runs__run_id__trades__trade_index__quotes_get"
    ),
}

EXPECTED_COACH_SKILLS = [
    "context",
    "observation",
    "evidence",
    "hypothesis",
    "setup",
    "trigger",
    "invalidation",
    "risk",
    "execution",
    "management",
    "review",
]


def test_existing_routes_preserve_operation_ids():
    spec = main.app.openapi()
    for (method, path), expected_op_id in EXTRACTED_ROUTES.items():
        operation = spec["paths"][path][method.lower()]
        assert operation["operationId"] == expected_op_id


def test_review_upload_preserves_custom_route_class():
    upload_routes = [
        route
        for route in main.review_upload.routes
        if isinstance(route, APIRoute) and route.path == "/api/ai/reviews" and "POST" in route.methods
    ]
    assert len(upload_routes) == 1
    assert isinstance(upload_routes[0], ReviewUploadRoute)
    # FastAPI wraps included routers in _IncludedRouter; verify live mounting.
    mounted = any(
        getattr(route, "original_router", None) is main.review_upload
        or route is upload_routes[0]
        for route in main.app.routes
    )
    assert mounted is True


def test_coach_lessons_preserve_types_order_and_unicode():
    assert list(coach_lessons.COURSE.keys()) == EXPECTED_COACH_SKILLS

    for key, skill in coach_lessons.COURSE.items():
        assert isinstance(skill, coach_lessons.Skill)
        assert isinstance(skill.cases, tuple)
        assert len(skill.cases) == 2
        for case in skill.cases:
            assert isinstance(case, coach_lessons.Case)
            assert isinstance(case.choices, tuple)
            assert len(case.choices) == 2
            assert isinstance(case.answer, int)
            assert case.answer in (0, 1)

    assert coach_lessons.COURSE["context"].title == "Context · market sessions"
    assert coach_lessons.COURSE["context"].cases[0].evidence == (
        "The practice window is 08:00–10:00 London, end exclusive. Today London is UTC+1. It is 09:00 UTC."
    )
    assert coach_lessons.COURSE["risk"].cases[1].choices == (
        "Block sizing",
        "Reuse a different pair’s size",
    )
