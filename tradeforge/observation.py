"""Narrow managed mode before routing. Legacy GETs can open provider sessions."""
import stat

from starlette.responses import JSONResponse

from . import supervisor_lock


def check_store_path(path):
    """A second profile must not reach this writer through a file alias."""
    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = path.with_name(path.name + suffix)
        if candidate.resolve() != candidate:
            raise RuntimeError("Linked profile store")
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise RuntimeError("Linked or nonregular profile store")


def check_profile(root, research):
    from .postgres import active

    catalog = root.resolve() / "database" / "trading.sqlite3"
    check_store_path(catalog)
    if research is not None:
        check_store_path(research.parent.resolve() / research.name)
    if supervisor_lock.managed():
        if research != root.resolve() / "research" / "tradeforge.sqlite3":
            raise RuntimeError("Supervision requires both stores in one standard profile")
        if active(catalog, "catalog") != active(research, "research"):
            raise RuntimeError("Inconsistent supervised database bindings")


class ObservationOnly:
    def __init__(self, app, *, research=False):
        self.app = app
        common = {"/api/health", "/api/datasets"}
        research_paths = common | {"/api/journal", "/api/operations/jobs"}
        self.paths = research_paths if research else common | {"/research" + p for p in research_paths}

    async def __call__(self, scope, receive, send):
        if supervisor_lock.managed():
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            if scope["type"] == "http":
                path = scope["path"].removeprefix(scope.get("root_path", ""))
                if scope["method"] != "GET" or path not in self.paths:
                    denied = JSONResponse({"detail": "Supervised observation only"}, status_code=403)
                    await denied(scope, receive, send)
                    return
        await self.app(scope, receive, send)
