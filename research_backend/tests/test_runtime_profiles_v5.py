from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from research_backend.app.runtime_profiles import Profile, build


@pytest.mark.parametrize("market", ["INDIA", "FX"])
def test_independent_profile(market):
    seen = []

    def factory(profile):
        seen.append(profile.market)
        return object()

    with TestClient(build(Profile(market=market, name="test"), factory, lambda: 100)) as client:
        assert client.get("/v2/health").json() == {"market": market, "jobs": "off", "mode": "read-only"}
        assert seen == [market]
        assert client.post("/v2/health").status_code == 400
        assert client.request("GET", "/v2/health", content=b"a").status_code == 400
        assert client.get("/v2/health?x=" + "a" * 4096).status_code == 400
        assert (
            client.get(
                "/v2/news/events",
                params={
                    "venue": "FX" if market == "INDIA" else "NSE",
                    "subject": "ABC",
                    "horizon": "session",
                    "cutoff_ms": 0,
                },
            ).status_code
            == 403
        )
        assert all(route.methods <= {"GET", "HEAD"} for route in client.app.routes)


@pytest.mark.parametrize(
    "bad",
    [
        {"market": "BOTH"},
        {"jobs": "on"},
        {"concurrency": True},
        {"concurrency": 5},
        {"campaign": True},
        {"market": "legacy"},
    ],
)
def test_no_implicit_fallback(bad):
    with pytest.raises(ValidationError):
        Profile.model_validate({"market": "FX", "name": "test", **bad})


def test_exhausted_reader_never_queues_or_blocks_peer():
    entered, release = Event(), Event()

    class Slow:
        def authorize(self, *args):
            entered.set()
            release.wait(5)
            raise TimeoutError

    def client(m):
        return TestClient(build(Profile(market=m, name="test"), lambda _: Slow(), lambda: 100))

    with client("FX") as fx, client("INDIA") as india, ThreadPoolExecutor(1) as pool:
        task = pool.submit(fx.get, "/v2/news/events?venue=FX&subject=A&horizon=session&cutoff_ms=1")
        try:
            assert entered.wait(3)
            assert fx.get("/v2/health").status_code == 429
            assert india.get("/v2/health").status_code == 200
        finally:
            release.set()
        assert task.result().status_code == 503
        assert fx.get("/v2/health").status_code == 200
