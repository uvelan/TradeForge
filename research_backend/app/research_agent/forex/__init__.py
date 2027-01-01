from ...research_tools.forex import Forex
from .. import Coordinator


class ForexCoordinator(Coordinator):
    allowed = frozenset(Forex.tools) - {"run_backtest", "simulate_order"}
    venues = frozenset(("FX",))
