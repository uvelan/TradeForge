"""Projection from a caller-verified frozen FX recording. No cash MCP dependency."""

from .. import Catalogue


class Forex(Catalogue):
    venues = frozenset(("FX",))
    tools = {
        "recording": {"sequence", "gaps", "received_ms"},
        "session": {"open_ms", "rollover_ms", "carry_minor"},
        "spread": {"bid", "ask", "age_ms"},
        "peer": {"orientation", "fresh", "age_ms"},
        "macro": {"origins", "conflicts", "material", "omissions"},
        "receipt": {"net_minor", "cost_minor"},
        "risk": {"headroom_minor", "leg_minor", "locked"},
    }
    resolved = frozenset(("receipt",))
