"""The operator projection has no provider, order, runtime, file selection or grant interface."""
import pytest
from fastapi.testclient import TestClient

from research_backend.app.replay import reports
from tradeforge.api import create_app


@pytest.fixture
def local(tmp_path, monkeypatch):
    for suffix in ("SNAPSHOT", "MANIFEST_SHA256", "NAMES_SHA256"):
        monkeypatch.delenv("TRADEFORGE_V31_" + suffix, raising=False)
    application = create_app(storage=tmp_path)
    # No lifespan needed to serve a derived report. Never initialize a broker or catalog.
    return application, TestClient(application, base_url="http://127.0.0.1")


def test_default_disabled_and_request_cannot_select_source(local, monkeypatch, tmp_path):
    _, client = local
    response = client.get("/api/v31/report?snapshot=untrusted")
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    for name, value in (("SNAPSHOT", str(tmp_path)), ("NAMES_SHA256", "a" * 64), ("MANIFEST_SHA256", "b" * 64)):
        monkeypatch.setenv("TRADEFORGE_V31_" + name, value)
    (tmp_path / "private").write_text("not report data")
    assert client.get("/api/v31/report").content == response.content


def test_only_get_can_serve_the_projection(local):
    application, client = local
    application.state.v31_report = reports.synthetic
    response = client.get("/api/v31/report")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json()["mode"] == "synthetic"
    assert response.json()["version"] == 1
    assert client.get("/api/v31/report", headers={"Origin": "https://foreign.invalid"}).status_code == 403
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        assert client.request(method, "/api/v31/report").status_code == 405


def test_failed_provider_never_discloses_exception_or_previous_receipt(local):
    application, client = local
    application.state.v31_report = reports.synthetic
    assert client.get("/api/v31/report").status_code == 200

    def unavailable():
        raise ValueError("private path")

    application.state.v31_report = unavailable
    response = client.get("/api/v31/report")
    assert response.status_code == 503 and response.json() == {"detail": "Verified evaluation unavailable"}
