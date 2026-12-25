import os
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
import pytest

@pytest.fixture
def client(tmp_path,monkeypatch,request):
    # Config path must be overridden before importing backend app modules.
    from research_backend.app import db,config,domain,storage
    path=tmp_path/'test.sqlite3'
    monkeypatch.setattr(db,'DATABASE',path)
    monkeypatch.setattr(config,'DATABASE',path)
    for mod,attr,subfolder in [(domain,'EXPORT_DIR','exports'),(domain,'JOURNAL_DIR','journal'),(storage,'MARKET_DIR','market')]:
        target=tmp_path/subfolder
        target.mkdir(exist_ok=True)
        monkeypatch.setattr(mod,attr,target)
    monkeypatch.setattr(domain,'JOURNAL_FILE',tmp_path/'journal'/'Forex Intraday Trading - Master Learning Journal.md')
    from fastapi.testclient import TestClient
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from research_backend.app.main import app
    # Configure testserver trusted host for tests only; production defaults to localhost/127.0.0.1.
    for middleware in app.user_middleware:
        if middleware.cls is TrustedHostMiddleware:
            hosts = list(middleware.kwargs.get("allowed_hosts", ()))
            if "testserver" not in hosts:
                monkeypatch.setitem(middleware.kwargs, "allowed_hosts", [*hosts, "testserver"])
    monkeypatch.setattr(app, "middleware_stack", None)
    if "canonical_successors" in request.fixturenames:
        # These fixtures drive claim/publish themselves. Install the guard before
        # lifespan can submit its first real claim to the background executor.
        monkeypatch.setattr("research_backend.app.historical_strategy_worker.claim",lambda _:None)
    # A restart must release the real API lifespan and its worker/DB ownership
    # before a second process or TestClient opens the same profile.
    with ExitStack() as lifespan:
        class RestartableClient(TestClient):
            def close_for_restart(self):
                if self.portal is None:
                    raise RuntimeError("The test API is already offline")
                lifespan.close()

            @contextmanager
            def offline(self):
                self.close_for_restart()
                try:
                    yield
                finally:
                    lifespan.enter_context(self)

            def request(self, *args, **kwargs):
                if self.portal is None:
                    raise RuntimeError("The test API is offline")
                return super().request(*args, **kwargs)

        yield lifespan.enter_context(RestartableClient(app))

@pytest.fixture
def plan():
    return {'symbol':'EURUSD','direction':'BUY','strategy':'CRT candidate','session':'LONDON','timeframe':'M5',
    'context':'Higher timeframe trend is bullish','observation':'Prior session low was swept',
    'evidence':'An M5 bar closed back in range','hypothesis':'Price may reverse into range',
    'setup':'Sweep and range reclaim conditions','trigger':'Wait for M5 close above range',
    'invalidation':'Below the swept session low','management':'Do not move stop prematurely',
    'entry':'1.08500','stop':'1.08300','target':'1.08900',
    'equity_usd':'10000','risk_percent':'0.5','pip_value_per_lot_usd':'10'}
