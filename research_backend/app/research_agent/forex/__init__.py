from .. import Coordinator


class ForexCoordinator(Coordinator):
    venues = frozenset(("FX",))
