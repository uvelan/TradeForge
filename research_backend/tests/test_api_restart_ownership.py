"""The restart fixture suspends real workers and restores exclusive ownership."""

import pytest
from fastapi.testclient import TestClient

from tradeforge.supervisor_lock import Busy


def test_restart_releases_then_restores_single_owner_after_error(client):
    with pytest.raises(Busy):
        with TestClient(client.app):
            pytest.fail("Two API owners")
    with pytest.raises(ValueError, match="interruption"):
        with client.offline():
            with pytest.raises(RuntimeError, match="offline"):
                client.get("/api/health")
            with TestClient(client.app) as replacement:
                assert replacement.get("/api/health").status_code == 200
            raise ValueError("interruption")
    assert client.get("/api/health").status_code == 200
    with pytest.raises(Busy):
        with TestClient(client.app):
            pytest.fail("Original owner was not restored")
    client.close_for_restart()
    with TestClient(client.app) as final:
        assert final.get("/api/health").status_code == 200
