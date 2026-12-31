"""Read-only loopback presentation. Never load terminal services or a broker."""
import os
from pathlib import Path

from fastapi import FastAPI, Request
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def local_only(request: Request, call_next):
    if request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse({}, status_code=403)
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
def health():
    return {"viewer": "synthetic"}


@app.get("/")
def index(request: Request):
    if "paper-rehearsal" not in request.query_params:
        return RedirectResponse("/?paper-rehearsal")
    return FileResponse(DIST / "index.html")


if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"))


@app.get("/api/paper-rehearsal")
def paper_rehearsal():
    """Synthetic controller only. Neither the pin nor the path is a request parameter."""
    headers = {"Cache-Control": "no-store"}
    folder = os.environ.get("TRADEFORGE_REHEARSAL_DIR")
    pin = os.environ.get("TRADEFORGE_REHEARSAL_PIN")
    if not folder or not pin:
        return JSONResponse({"detail": "Rehearsal disabled"}, status_code=404, headers=headers)
    try:
        from scripts.paper_reporting import report

        profile = Path(folder).resolve(strict=True)
        if not Path(folder).is_absolute() or profile.is_relative_to(ROOT):
            raise ValueError("External profile required")
        for name in ("TRADEFORGE_STORAGE", "TRADEFORGE_DATA_DIR"):
            if location := os.environ.get(name):
                store = Path(location).resolve()
                if profile.is_relative_to(store) or store.is_relative_to(profile):
                    raise ValueError("Overlapping profile")
        return JSONResponse(report(profile, pin), headers=headers)
    except Exception:
        # Never leak a profile path, raw receipt or a stale cached healthy response.
        return JSONResponse({"detail": "Rehearsal evidence unavailable"}, status_code=503, headers=headers)
