"""India-only saved tool adapter. Unregistered data cannot fall through to a provider."""

from .. import PREVIEW, READ, RESOLVED, Catalogue


class India(Catalogue):
    venues = frozenset(("NSE", "BSE"))
    tools = READ | PREVIEW
    resolved = RESOLVED


def news(request, batches, listings, window, *, authority, calendar=()):
    from ...india_news.read import project
    from .. import Cell, Projection, Request

    req = Request.model_validate(request)
    s = req.snapshot
    if (
        req.tool != "analyze_news"
        or req.subject != s.scope.subject
        or req.purpose != "research"
        or req.reference != s.id
    ):
        raise PermissionError("Wrong evidence request")
    view = project(s, batches, listings, window, authority=authority, purpose="model", calendar=calendar)
    values = dict(
        origins=len(set(c.origin for c in view.evidence.claims)),
        conflicts=view.conflicts + view.retractions,
        omissions=view.unresolved
        + view.archived
        + sum(c.state not in ("complete", "verified_empty") for c in view.evidence.coverage),
    )
    return Projection(
        request=req,
        access="model",
        dataset="historical",
        fields=tuple(
            Cell(name=k, value=v, scope=s.scope, available_ms=s.scope.cutoff_ms, source=s.id) for k, v in values.items()
        ),
        expires_ms=min(s.expires_ms, view.window.expires_ms, *(b.request.grant.expires_ms for b in batches)),
    )
