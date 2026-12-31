import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse

from .catalog import Catalog, CatalogIntegrityError
from .shadow_reads import ShadowReadError
from .database import open_database
from . import service_health, supervisor_lock
from .observation import ObservationOnly, check_profile
from .market import MT5Connection, MT5Unavailable, Simulator, Timeframe

logger = logging.getLogger(__name__)

ALLOWED_HOSTS = ("localhost", "127.0.0.1")
ALLOWED_ORIGINS = frozenset({
    "http://127.0.0.1:4180",
    "http://localhost:4180",
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:8000",
    "http://localhost:8000",
})


def _trusted_origin(raw: bytes) -> bool:
    try:
        value = raw.decode("ascii")
    except UnicodeDecodeError:
        return False
    if not value or value == "null":
        return False
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F or ch in "\\,;?#@" for ch in value):
        return False
    return value in ALLOWED_ORIGINS


class OriginPolicyMiddleware:
    """Reject duplicate, malformed, or untrusted Origin headers on all HTTP methods."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            origins = [value for name, value in scope.get("headers", ()) if name.lower() == b"origin"]
            if origins and (len(origins) != 1 or not _trusted_origin(origins[0])):
                denied = JSONResponse({"detail": "Untrusted origin"}, status_code=403)
                await denied(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _check_stores(catalog):
    from research_backend.app.db import one
    with catalog.engine.connect() as connection:
        connection.exec_driver_sql("SELECT 1 FROM dataset_versions LIMIT 1").close()
    one("SELECT 1 AS ok FROM journal_entries LIMIT 1")


class SimulationRequest(BaseModel):
    timeframe: Timeframe = Timeframe.M15
    start: int = 1_763_942_400
    end: int = 1_764_115_200


class BrokerImport(BaseModel):
    symbol: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._#+-]{0,31}$")
    timeframe: Timeframe
    start: int
    end: int


def _evaluation_report() -> dict:
    """Read a separately prepared, pinned snapshot. Never open the active paper ledger."""
    directory = os.environ.get("TRADEFORGE_V31_SNAPSHOT")
    manifest = os.environ.get("TRADEFORGE_V31_MANIFEST_SHA256")
    names = os.environ.get("TRADEFORGE_V31_NAMES_SHA256")
    if not (directory and manifest and names and Path(directory).is_absolute()):
        raise ValueError("No pinned snapshot")
    from research_backend.app.replay.contracts import snapshot
    from research_backend.app.replay.reports import project
    from scripts.v31_receipts import report
    inputs = snapshot(Path(directory), manifest_digest=manifest, names_digest=names)
    return project(report(inputs), sources=inputs)


def create_app(storage: Path | None = None, broker: MT5Connection | None = None) -> FastAPI:
    root = storage or Path(os.environ.get("TRADEFORGE_STORAGE", "storage"))
    mt5 = broker or MT5Connection(os.environ.get("TRADEFORGE_MT5_TERMINAL"))
    research_app = None
    if storage is None:
        from research_backend.app.main import app as research_app

    @asynccontextmanager
    async def resources(app: FastAPI):
        publication_database = None
        if research_app is not None:
            from research_backend.app.db import DATABASE
            publication_database = DATABASE
        with supervisor_lock.api_owner(root, publication_database.parent if publication_database else None):
            check_profile(root, publication_database)
            engine = open_database(root)
            try:
                app.state.catalog = Catalog(root, engine, publication_database=publication_database)
                logger.info("event=storage_ready")
                if research_app is None:
                    yield
                else:
                    async with research_app.router.lifespan_context(research_app):
                        if supervisor_lock.managed():
                            _check_stores(app.state.catalog)
                        yield
            finally:
                engine.dispose()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        started = False
        try:
            async with resources(app):
                started = True
                yield
        except Exception as exc:
            if not started and supervisor_lock.managed() and supervisor_lock.generation():
                service_health.startup_failure(root, supervisor_lock.generation(), exc)
            raise

    app = FastAPI(title="TradeForge", lifespan=lifespan)
    if research_app is not None:
        app.mount("/research", research_app)
    app.add_middleware(ObservationOnly)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    app.add_middleware(OriginPolicyMiddleware)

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

            return JSONResponse(report(Path(folder).resolve(), pin), headers=headers)
        except Exception:
            # Never leak a profile path, raw receipt or a stale cached healthy response.
            return JSONResponse({"detail": "Rehearsal evidence unavailable"}, status_code=503, headers=headers)

    @app.get("/api/v31/report")
    def evaluation():
        # The test server can supply its own fixture at startup. Requests cannot
        # select files, profiles, grant scopes, or operational commands.
        headers = {"Cache-Control": "no-store"}
        try:
            provider = getattr(app.state, "v31_report", _evaluation_report)
            return JSONResponse(provider(), headers=headers)
        except Exception:
            return JSONResponse({"detail": "Verified evaluation unavailable"}, status_code=503, headers=headers)

    @app.get("/api/health")
    def health():
        if supervisor_lock.managed():
            if research_app is None:
                raise HTTPException(503, "Research storage unavailable")
            try:
                _check_stores(app.state.catalog)
            except Exception as exc:
                service_health.startup_failure(root, supervisor_lock.generation(), exc, database=True)
                raise HTTPException(503, "Profile storage unavailable") from None
            return {"status": "ready", "timezone": "Asia/Kolkata", "mode": "observation",
                    "generation": supervisor_lock.generation()}
        return {"status": "ready", "timezone": "Asia/Kolkata"}

    @app.get("/api/mt5")
    def mt5_status():
        return {"status": "CONNECTED" if mt5.connected() else "DISCONNECTED"}

    @app.get("/api/datasets")
    def datasets():
        return app.state.catalog.list()

    @app.post("/api/datasets/simulation")
    def simulate(body: SimulationRequest):
        try:
            dataset_id = app.state.catalog.ingest(Simulator(), "EURUSD", body.timeframe, body.start, body.end)
        except CatalogIntegrityError as error:
            logger.exception("event=dataset_publication_integrity_failed")
            raise HTTPException(409, "Dataset integrity check failed") from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return {"id": dataset_id}

    @app.post("/api/datasets/mt5")
    def import_broker(body: BrokerImport):
        try:
            if body.timeframe.seconds > 1800:
                raise ValueError("MT5 import supports M1 through M30 until broker session boundaries are modeled")
            catalog = app.state.catalog
            catalog.validate_range(body.timeframe, body.start, body.end)
            server, scale, candles = mt5.historical_candles(body.symbol, body.timeframe, body.start, body.end)
            dataset_id = catalog.publish("mt5", server, "bid", scale, body.symbol,
                                         body.timeframe, body.start, body.end, candles)
        except MT5Unavailable as error:
            raise HTTPException(503, str(error)) from error
        except CatalogIntegrityError as error:
            logger.exception("event=dataset_publication_integrity_failed")
            raise HTTPException(409, "Dataset integrity check failed") from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return {"id": dataset_id}

    @app.get("/api/datasets/{dataset_id}")
    def read(dataset_id: str, cutoff: int | None = None):
        try:
            return app.state.catalog.read(dataset_id, cutoff)
        except ShadowReadError as error:
            raise HTTPException(409, str(error)) from error
        except KeyError as error:
            raise HTTPException(404, "Dataset not found") from error
        except (OSError, ValueError) as error:
            logger.exception("event=dataset_read_failed")
            raise HTTPException(409, "Dataset integrity check failed") from error

    return app


app = create_app()
