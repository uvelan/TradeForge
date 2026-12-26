"""Exercise real mounted apps with both storage roots isolated before import."""
import os
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest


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


def test_origin_policy_middleware(tmp_path):
    _run(tmp_path, """
        import asyncio
        import json
        from contextlib import asynccontextmanager

        assert api.ALLOWED_HOSTS == ('localhost', '127.0.0.1')
        assert api.ALLOWED_ORIGINS == frozenset({
            'http://127.0.0.1:4180', 'http://localhost:4180',
            'http://127.0.0.1:5173', 'http://localhost:5173',
            'http://127.0.0.1:8000', 'http://localhost:8000',
        })

        @asynccontextmanager
        async def offline_workers(app):
            yield

        async def raw_request(app, method, path, extra_headers=(), body=b''):
            headers = [(b'host', b'127.0.0.1'), (b'content-type', b'application/json'), *extra_headers]
            sent = []
            delivered = False

            async def receive():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {'type': 'http.request', 'body': body, 'more_body': False}
                return {'type': 'http.disconnect'}

            async def send(message):
                sent.append(message)

            scope = {
                'type': 'http',
                'asgi': {'version': '3.0'},
                'http_version': '1.1',
                'method': method,
                'scheme': 'http',
                'path': path,
                'raw_path': path.encode('ascii'),
                'query_string': b'',
                'root_path': '',
                'headers': headers,
                'client': ('127.0.0.1', 9000),
                'server': ('127.0.0.1', 8000),
            }
            await app(scope, receive, send)
            status = next(m['status'] for m in sent if m['type'] == 'http.response.start')
            payload = b''.join(m.get('body', b'') for m in sent if m['type'] == 'http.response.body')
            return status, json.loads(payload)

        with patch.object(main, 'manual_workers', offline_workers), client() as service:
            # Missing Origin allowed on both safe and mutating endpoints
            assert service.get('/api/health').status_code == 200
            assert service.post('/api/datasets/simulation', json={}).status_code == 200

            # Every allowlisted Origin allowed on safe and mutating endpoints
            for origin in sorted(api.ALLOWED_ORIGINS):
                assert service.get('/api/health', headers={'Origin': origin}).status_code == 200, origin
                assert service.post('/api/datasets/simulation', json={}, headers={'Origin': origin}).status_code == 200, origin

            # Untrusted host rejected by TrustedHostMiddleware
            assert service.get('/api/health', headers={'Host': 'evil.test'}).status_code == 400

            # Duplicate, null, malformed, wrong port, wrong scheme, and lookalike hosts rejected on BOTH safe and mutating
            rejected_header_sets = [
                [(b'origin', b'http://127.0.0.1:4180'), (b'origin', b'http://127.0.0.1:4180')],
                [(b'origin', b'http://127.0.0.1:4180'), (b'ORIGIN', b'https://evil.test')],
                [(b'origin', b'null')],
                [(b'origin', b'NULL')],
                [(b'origin', b'')],
                [(b'origin', b' http://127.0.0.1:4180')],
                [(b'origin', b'http://127.0.0.1:4180 ')],
                [(b'origin', b'http://127.0.0.1:4180\\t')],
                [(b'origin', b'http://127.0.0.1:4180/')],
                [(b'origin', b'http://127.0.0.1:4180/path')],
                [(b'origin', b'http://127.0.0.1:4180?x=1')],
                [(b'origin', b'http://127.0.0.1:4180#frag')],
                [(b'origin', b'http://user@127.0.0.1:4180')],
                [(b'origin', b'http://127.0.0.1:4180\\\\')],
                [(b'origin', b'http://127.0.0.1:4180,http://evil.test')],
                [(b'origin', b'http://127.0.0.1:4180;x=1')],
                [(b'origin', b'http://127.0.0.1:4180\\xe9')],
                [(b'origin', b'http://127.0.0.1:04180')],
                [(b'origin', b'http://127.0.0.1:9999')],
                [(b'origin', b'http://127.0.0.1:80')],
                [(b'origin', b'http://127.0.0.1')],
                [(b'origin', b'https://127.0.0.1:4180')],
                [(b'origin', b'HTTP://127.0.0.1:4180')],
                [(b'origin', b'http://127.0.0.1.evil.test:4180')],
                [(b'origin', b'http://localhost.evil.test:4180')],
                [(b'origin', b'http://127.0.0.2:4180')],
                [(b'origin', b'http://[::1]:4180')],
            ]
            for extra in rejected_header_sets:
                for method, path, body in (
                    ('GET', '/api/health', b''),
                    ('POST', '/api/datasets/simulation', b'{}'),
                ):
                    status, payload = asyncio.run(raw_request(api.app, method, path, extra, body))
                    assert status == 403 and payload == {'detail': 'Untrusted origin'}, (method, extra, status, payload)

            # Managed observation mode preserves read-only /api/health with missing/allowed origin and rejects untrusted origin
            with patch.object(supervisor_lock, 'managed', return_value=True), patch.object(supervisor_lock, 'generation', return_value='g'):
                assert service.get('/api/health').status_code == 200
                assert service.get('/api/health', headers={'Origin': 'http://127.0.0.1:4180'}).status_code == 200
                denied = service.get('/api/health', headers={'Origin': 'null'})
                assert denied.status_code == 403 and denied.json() == {'detail': 'Untrusted origin'}
    """)


def test_postgres_vault_hardening(tmp_path, monkeypatch):
    from tradeforge import postgres

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    folder = tmp_path / "TradeForge" / "Postgres"
    folder.mkdir(parents=True)
    target = folder / "app.bin"

    for bad_role in ("../app", "app/sub", "app\\sub", ""):
        with pytest.raises(ValueError, match="Invalid PostgreSQL role"):
            postgres.settings(bad_role)

    target.write_bytes(b"x" * (postgres.MAX_VAULT_BYTES + 1))
    with pytest.raises(OSError, match="Unsafe credential storage"):
        postgres.settings("app")

    other = tmp_path / "alias.bin"
    other.write_bytes(b"ciphertext")
    target.unlink()
    target.hardlink_to(other)
    with pytest.raises(OSError, match="Unsafe credential storage"):
        postgres.settings("app")

    target.unlink()
    try:
        target.symlink_to(other)
    except OSError:
        target.write_bytes(b"ciphertext")
        monkeypatch.setattr(Path, "is_symlink", lambda self: self == target)
    with pytest.raises(OSError, match="Linked credential storage"):
        postgres.settings("app")

    monkeypatch.setenv("LOCALAPPDATA", "relative/path")
    with pytest.raises(OSError, match="absolute path"):
        postgres.settings("app")
