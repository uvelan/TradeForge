"""India-only saved tool adapter. Unregistered data cannot fall through to a provider."""

from .. import PREVIEW, READ, RESOLVED, Catalogue


class India(Catalogue):
    venues = frozenset(("NSE", "BSE"))
    tools = READ | PREVIEW
    resolved = RESOLVED
