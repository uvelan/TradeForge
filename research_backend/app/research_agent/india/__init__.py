from .. import Coordinator


class IndiaCoordinator(Coordinator):
    venues = frozenset(("NSE", "BSE"))
