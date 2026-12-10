"""Disposable recorded-evidence fixture. No active watch or native MT5 connection."""
from .evaluator_browser_app import app
from research_backend.app import main

@main.app.post("/api/test/recorded-clock-fixtures")
def recorded_clock_fixtures():
    from .recorded_clock_fixture import seed
    return seed()
