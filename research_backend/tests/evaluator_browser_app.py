"""Playwright-only app with an explicitly allowlisted canonical synthetic fixture."""
from functools import lru_cache
import os
import sys
from pathlib import Path
from tempfile import gettempdir

storage = Path(os.environ["TRADEFORGE_STORAGE"]).resolve()
data = Path(os.environ["TRADEFORGE_DATA_DIR"]).resolve()
if not storage.is_relative_to(Path(gettempdir()).resolve()) or not storage.name.startswith("tradeforge-e2e-") or data != storage/"research":
    raise RuntimeError("The fixture app requires an isolated Playwright archive")

# Keep the offline browser app isolated from an installed local terminal.
sys.modules["MetaTrader5"] = None
# An intentionally offline broker triggers Yahoo fallback. Keep ordinary CI offline.
if os.environ.get("TRADEFORGE_LIVE_YAHOO") != "1":
    sys.modules["yfinance"] = None

from tradeforge.api import app
from research_backend.app import historical_strategy_inputs, historical_strategy_routes
from research_backend.app import strategy_evaluation_routes as routes
from research_backend.app import strategy_evaluation_sources as sources


@lru_cache(maxsize=1)
def fixture_catalog():
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    try:
        from test_strategy_evaluator import seed_fixture
        return [seed_fixture()]
    finally:
        sys.path.pop(0)


sources.selection_catalog = fixture_catalog
# Browser fixtures must never poll real accounts or public fallback feeds.
from fastapi import HTTPException
from research_backend.app.markets import quote_routing, daily_adapters, minute_routing, yahoo_reference


async def offline_quote(*args):
    raise HTTPException(503, "Offline browser fixture")


def offline_archive(*args):
    raise HTTPException(503, "Offline browser fixture")


quote_routing.read_quote = offline_quote
yahoo_reference.download = offline_archive
daily_adapters.dukascopy = offline_archive
minute_routing.archive_rows = offline_archive
routes.selection_catalog = fixture_catalog

historical_strategy_inputs.selection_catalog = fixture_catalog
historical_strategy_routes.selection_catalog = fixture_catalog


def _synthetic_report():
    from research_backend.app.replay.reports import synthetic
    return synthetic()


app.state.v31_report = _synthetic_report
