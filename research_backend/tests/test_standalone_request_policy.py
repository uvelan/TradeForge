"""Standalone research_backend request policy regression tests (Frozen Shared C/E)."""
from fastapi.testclient import TestClient
import pytest

from research_backend.app import main


def _client(base_url="http://127.0.0.1:8000"):
    return TestClient(main.app, base_url=base_url)


def test_default_policy_constants():
    assert main.ALLOWED_HOSTS == ("localhost", "127.0.0.1")
    assert main.ALLOWED_ORIGINS == {
        "http://127.0.0.1:4180",
        "http://localhost:4180",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    }


@pytest.mark.parametrize("host", ["localhost", "localhost:8000", "127.0.0.1", "127.0.0.1:4180"])
def test_allowed_hosts_preserve_health(host):
    client = _client(base_url=f"http://{host}")
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["mode"] == "LOCAL_SINGLE_USER"
    assert body["execution_enabled"] is False


@pytest.mark.parametrize("host", ["testserver", "evil.com", "localhost.evil.com", "127.0.0.1.evil.com"])
def test_untrusted_hosts_rejected(host):
    client = _client(base_url="http://127.0.0.1:8000")
    response = client.get("/api/health", headers={"host": host})
    assert response.status_code == 400


@pytest.mark.parametrize("origin", sorted(main.ALLOWED_ORIGINS))
def test_allowed_origins_accepted_on_safe_and_mutating(origin):
    client = _client()
    assert client.get("/api/health", headers={"origin": origin}).status_code == 200
    post_response = client.post("/api/risk/evaluate", json={}, headers={"origin": origin})
    # Request passes origin middleware (422 from payload validation, not 403).
    assert post_response.status_code == 422


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_missing_origin_allowed_on_non_markets_mutating_methods(method):
    client = _client()
    response = client.request(method, "/api/risk/evaluate")
    assert response.status_code in (405, 422)


def test_markets_routes_keep_stricter_missing_origin_rule():
    client = TestClient(main.app, client=("127.0.0.1", 1000), base_url="http://127.0.0.1:8000")
    response = client.post("/api/markets/quotes", json={})
    assert response.status_code == 403
    assert response.json() == {"detail": "Use a trusted local terminal tab"}


@pytest.mark.parametrize(
    "bad_origin",
    [
        "null",
        "",
        "not-a-url",
        "http://[invalid",
        "http://[::1",
        "http://127.0.0.1:4180/",
        "http://127.0.0.1:4180/path",
        "http://127.0.0.1:4180?a=1",
        "http://127.0.0.1:4180#",
        "http://user@127.0.0.1:4180",
        "https://127.0.0.1:4180",
        "http://127.0.0.1:9999",
        "http://127.0.0.1:80",
        "http://127.0.0.1",
        "http://127.0.0.1:04180",
        "http://127.0.0.1.evil.com:4180",
        "http://localhost.evil.com:5173",
        "http://evil-localhost:4180",
        "http://127.0.0.1:4180, http://evil.com",
    ],
)
@pytest.mark.parametrize("method,path", [("GET", "/api/health"), ("POST", "/api/risk/evaluate"), ("PUT", "/api/risk/evaluate"), ("PATCH", "/api/risk/evaluate"), ("DELETE", "/api/risk/evaluate")])
def test_untrusted_origin_rejected_everywhere(method, path, bad_origin):
    client = _client()
    response = client.request(method, path, headers={"origin": bad_origin})
    assert response.status_code == 403
    assert response.json() == {"detail": "Untrusted origin"}


@pytest.mark.parametrize(
    "pair",
    [
        ("http://127.0.0.1:4180", "http://127.0.0.1:4180"),
        ("http://127.0.0.1:4180", "http://evil.com"),
    ],
)
@pytest.mark.parametrize("method,path", [("GET", "/api/health"), ("POST", "/api/risk/evaluate")])
def test_duplicate_origin_headers_rejected(method, path, pair):
    client = _client()
    response = client.request(method, path, headers=[("origin", pair[0]), ("origin", pair[1])])
    assert response.status_code == 403
    assert response.json() == {"detail": "Untrusted origin"}


@pytest.mark.parametrize("bad_origin", ["http://127.0.0.1:4180\x00", "\x00http://127.0.0.1:4180", "http://127.0.0.1:4180\x1f", "http://127.0.0.1:4180\x7f"])
def test_control_chars_in_origin_rejected(bad_origin):
    import asyncio
    import json

    assert main._origin_key(bad_origin) is None
    messages = []

    async def app(scope, receive, send):
        pytest.fail("Request with control character in Origin must not reach app")

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    middleware = main.OriginPolicyMiddleware(app)
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/health",
        "headers": [(b"origin", bad_origin.encode("latin-1"))],
    }
    asyncio.run(middleware(scope, receive, send))
    assert messages[0]["status"] == 403
    assert json.loads(messages[1]["body"]) == {"detail": "Untrusted origin"}


@pytest.mark.parametrize(
    "mixed_origin",
    [
        "HTTP://127.0.0.1:4180",
        "http://LOCALHOST:4180",
        "hTtP://LocalHost:8000",
    ],
)
def test_uppercase_origin_rejected_matching_gateway(mixed_origin):
    from tradeforge import api as gateway

    assert isinstance(main.ALLOWED_HOSTS, tuple)
    assert main.ALLOWED_HOSTS == gateway.ALLOWED_HOSTS
    assert main._origin_key(mixed_origin) not in main.ALLOWED_ORIGINS
    assert gateway._trusted_origin(mixed_origin.encode("ascii")) is False
