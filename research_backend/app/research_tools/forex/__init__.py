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


def macro(request, journal, access, clock_ms):
    from ...fx_news.read import Access, project
    from .. import Cell, Projection, Request

    req = Request.model_validate(request)
    snap = req.snapshot
    if (
        req.tool != "macro"
        or req.purpose != "research"
        or req.reference != snap.id
        or req.subject != snap.scope.subject
    ):
        raise PermissionError("Unbound macro evidence")

    def permitted(snapshot):
        grant = Access.model_validate(access(snapshot))
        if not grant.model:
            raise PermissionError("No model-use right")
        return grant

    view = project(journal, snap, permitted, clock_ms)
    values = dict(
        origins=len({(c.origin, c.id) for c in view.evidence.claims}),
        omissions=sum(c.state not in ("complete", "verified_empty") for c in view.evidence.coverage),
        conflicts=int(view.gate != "clear"),
    )
    return Projection(
        request=req,
        fields=tuple(
            Cell(name=k, value=v, source=snap.id, scope=snap.scope, available_ms=snap.scope.cutoff_ms)
            for k, v in values.items()
        ),
        access="model",
        dataset="historical",
        expires_ms=view.expires_ms,
    )
