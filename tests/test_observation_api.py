"""Exercise real mounted apps with both storage roots isolated before import."""
import os
import subprocess
import sys
from pathlib import Path
from textwrap import dedent


def _run(tmp_path, body, *, colocated=False):
    env = {k: v for k, v in os.environ.items() if not k.startswith("TRADEFORGE_")}
    env.update(TRADEFORGE_STORAGE=str(tmp_path),
               TRADEFORGE_DATA_DIR=str(tmp_path if colocated else tmp_path / "research"),
               LOCALAPPDATA=str(tmp_path))
    program = """
import sys
sys.modules['MetaTrader5'] = None
sys.modules['yfinance'] = None
from unittest.mock import patch
from fastapi.testclient import TestClient
from tradeforge import api, supervisor_lock
from research_backend.app import main, db

def client(app=api.app):
    return TestClient(app, base_url='http://127.0.0.1')
"""
    subprocess.run([sys.executable, "-B", "-c", program + dedent(body)], env=env,
                   cwd=Path(__file__).resolve().parents[1], check=True, timeout=90)


def test_observation_checks_both_stores_and_starts_no_provider_or_legacy_jobs(tmp_path):
    _run(tmp_path, """
        with (patch.object(supervisor_lock, 'managed', return_value=True),
              patch.object(supervisor_lock, 'generation', return_value='test-run'),
              patch.object(main, 'manual_workers', side_effect=AssertionError),
              patch.object(main.market_routes.providers, 'load_kite', side_effect=AssertionError),
              client() as service):
            ready = service.get('/api/health').json()
            assert ready['status']=='ready' and ready['generation']=='test-run'
            assert ready['mode']=='observation'
            for path in ['/api/datasets', '/research/api/health', '/research/api/datasets', '/research/api/journal']:
                assert service.get(path).status_code == 200, path
            for path in ['/api/mt5', '/research/api/quote', '/research/api/markets/kite']:
                assert service.get(path).status_code == 403, path
            for path in ['/api/datasets/simulation', '/api/datasets/mt5', '/research/api/journal']:
                assert service.post(path,json={}).status_code == 403, path
            assert service.get('/api/datasets').json()==[]
            for module, attr in [(db, 'one'), (api.app.state.catalog.engine, 'connect')]:
                with patch.object(module, attr, side_effect=RuntimeError('private diagnostic')):
                    error = service.get('/api/health')
                    assert error.status_code == 503 and 'private diagnostic' not in error.text
                assert service.get('/api/health').json() == ready
        with (patch.object(supervisor_lock, 'managed', return_value=True),
              patch.object(main, 'mt5_connection', side_effect=AssertionError),
              client(main.app) as standalone):
            assert standalone.get('/api/journal').json() == []
            assert standalone.get('/api/overview').status_code == 403
            assert standalone.post('/api/journal', json={}).status_code == 403
    """)


def test_competing_launch_fails_before_store_initialization_and_releases_locks(tmp_path):
    _run(tmp_path, """
        with patch.object(supervisor_lock, 'managed', return_value=True):
            with patch.object(api, 'open_database', side_effect=AssertionError):
                try:
                    with client(api.create_app(db.DATABASE.parent / 'other')):
                        raise AssertionError('managed catalog-only startup')
                except RuntimeError as exc:
                    assert 'both stores' in str(exc)
            with client():
                with (patch.object(api, 'open_database', side_effect=AssertionError),
                      patch.object(main, 'initialize', side_effect=AssertionError)):
                    for other in [api.create_app(), main.app]:
                        try:
                            with client(other):
                                raise AssertionError('duplicate owner')
                        except supervisor_lock.Busy:
                            pass
            with patch.object(main, 'initialize', side_effect=RuntimeError('offline')):
                try:
                    with client():
                        raise AssertionError('owner survived bad startup')
                except RuntimeError as exc:
                    assert str(exc)=='offline'
            with client() as restarted:
                assert restarted.get('/api/health').json()['status']=='ready'
    """)


def test_manual_and_supervised_launchers_share_the_research_lock(tmp_path):
    _run(tmp_path, """
        from contextlib import asynccontextmanager
        starts = []

        @asynccontextmanager
        async def offline_workers(app):
            starts.append('manual')
            yield

        with patch.object(main, 'manual_workers', offline_workers):
            with client(main.app):
                with (patch.object(supervisor_lock, 'managed', return_value=True),
                      patch.object(api, 'check_profile', side_effect=AssertionError),
                      patch.object(api, 'open_database', side_effect=AssertionError)):
                    try:
                        with client():
                            raise AssertionError('competing launch')
                    except supervisor_lock.Busy:
                        pass
            with client() as manual:
                assert manual.get('/api/health').json()=={'status':'ready','timezone':'Asia/Kolkata'}
                assert manual.post('/api/datasets/simulation',json={}).status_code==200
            assert starts == ['manual', 'manual']
    """)


def test_manual_colocated_stores_allow_only_the_mounted_lifespan(tmp_path):
    _run(tmp_path, """
        from contextlib import asynccontextmanager
        @asynccontextmanager
        async def isolated_workers(app):
            yield

        with patch.object(main, 'manual_workers', isolated_workers), client() as manual:
            assert manual.get('/api/health').status_code == 200
            assert manual.get('/research/api/datasets').json() == []
            try:
                with client(main.app):
                    raise AssertionError('competing research server')
            except supervisor_lock.Busy:
                pass
    """, colocated=True)


def test_managed_profile_rejects_shared_files_and_partial_bindings_before_open(tmp_path):
    _run(tmp_path, """
        from tradeforge import postgres
        with (patch.object(supervisor_lock, 'managed', return_value=True),
              patch.object(api, 'open_database', side_effect=AssertionError)):
            with patch.object(postgres, 'active', side_effect=[True, False]):
                try:
                    with client():
                        raise AssertionError('mixed bindings')
                except RuntimeError as exc:
                    assert 'bindings' in str(exc)
            root = db.DATABASE.parent.parent
            other = root / 'other.sqlite3'
            other.write_bytes(b'synthetic')
            stores = (root / 'database' / 'trading.sqlite3', db.DATABASE)
            for path in (p.with_name(p.name + suffix) for p in stores
                         for suffix in ('', '-journal', '-wal', '-shm')):
                path.parent.mkdir(exist_ok=True)
                path.hardlink_to(other)
                try:
                    with client():
                        raise AssertionError('aliased database')
                except RuntimeError as exc:
                    assert 'Linked' in str(exc)
                finally:
                    path.unlink()
            assert other.read_bytes() == b'synthetic'
    """)


def test_unavailable_postgres_aborts_startup_without_fallback(tmp_path):
    _run(tmp_path, """
        from tradeforge import postgres
        with (patch.object(supervisor_lock, 'managed', return_value=True),
              patch.object(postgres, 'active', return_value=True),
              patch.object(postgres, 'wake', side_effect=OSError('WSL unavailable')),
              patch.object(main, 'initialize', side_effect=AssertionError)):
            try:
                with client():
                    raise AssertionError('profile silently opened another database')
            except OSError as exc:
                assert str(exc) == 'WSL unavailable'
        assert not db.DATABASE.exists()
        assert not (db.DATABASE.parent.parent / 'database' / 'trading.sqlite3').exists()
    """)
