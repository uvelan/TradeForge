import os
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
import pytest

@pytest.fixture(scope="session")
def pristine_client_schema(tmp_path_factory):
    """Build a closed, empty SQLite schema once, without starting an API."""
    from research_backend.app import db
    path = tmp_path_factory.mktemp("client-schema") / "empty.sqlite3"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(db, "DATABASE", path)
        with db.transaction() as conn:
            db.initialize_sqlite(conn)
    # A main-file copy is valid only after the last connection has closed
    # and checkpointed every WAL frame. Never share a writable database.
    assert not path.with_name(path.name + "-wal").exists()
    return path.read_bytes()


@pytest.fixture
def manual_historical_claims(monkeypatch):
    """Only a test that claims historical work itself may suppress the competing worker."""
    monkeypatch.setattr("research_backend.app.historical_strategy_worker.claim", lambda _: None)


@pytest.fixture
def client(tmp_path,monkeypatch,request,pristine_client_schema):
    # Config path must be overridden before importing backend app modules.
    from research_backend.app import db,config,domain,storage
    path=tmp_path/'test.sqlite3'
    # The real lifespan still validates, initializes and owns each new file.
    # Preserve any deliberately staged database or sidecars for startup tests.
    if not any(tmp_path.glob("test.sqlite3*")):
        with path.open("xb") as target:
            target.write(pristine_client_schema)
    monkeypatch.setattr(db,'DATABASE',path)
    monkeypatch.setattr(config,'DATABASE',path)
    for mod,attr,subfolder in [(domain,'EXPORT_DIR','exports'),(domain,'JOURNAL_DIR','journal'),(storage,'MARKET_DIR','market')]:
        target=tmp_path/subfolder
        target.mkdir(exist_ok=True)
        monkeypatch.setattr(mod,attr,target)
    monkeypatch.setattr(domain,'JOURNAL_FILE',tmp_path/'journal'/'Forex Intraday Trading - Master Learning Journal.md')
    from fastapi.testclient import TestClient
    from research_backend.app.main import app
    if {"canonical_successors", "manual_historical_claims"}.intersection(request.fixturenames):
        # These fixtures drive claim/publish themselves. Install the guard before
        # lifespan can submit its first real claim to the background executor.
        request.getfixturevalue("manual_historical_claims")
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

        yield lifespan.enter_context(RestartableClient(app, base_url="http://127.0.0.1"))

@pytest.fixture
def plan():
    return {'symbol':'EURUSD','direction':'BUY','strategy':'CRT candidate','session':'LONDON','timeframe':'M5',
    'context':'Higher timeframe trend is bullish','observation':'Prior session low was swept',
    'evidence':'An M5 bar closed back in range','hypothesis':'Price may reverse into range',
    'setup':'Sweep and range reclaim conditions','trigger':'Wait for M5 close above range',
    'invalidation':'Below the swept session low','management':'Do not move stop prematurely',
    'entry':'1.08500','stop':'1.08300','target':'1.08900',
    'equity_usd':'10000','risk_percent':'0.5','pip_value_per_lot_usd':'10'}
