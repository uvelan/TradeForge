from ...research_tools.india import India
from .. import Coordinator


class IndiaCoordinator(Coordinator):
    allowed = frozenset(India.tools) - {"run_backtest", "simulate_order"}
    venues = frozenset(("NSE", "BSE"))
