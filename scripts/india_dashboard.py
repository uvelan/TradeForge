"""Optional loopback read adapter while an older main API owns the recorder."""
from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware
from research_backend.app.india_paper import router

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
app.include_router(router, prefix="/research/api/markets/agents")
