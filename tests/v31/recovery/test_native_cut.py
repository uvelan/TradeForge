import pytest

from research_backend.app import db, paper_ledger, paper_session
from research_backend.app.markets import providers, rolling, stream_store
from scripts.paper_example import Example


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "bridge.db")
    db.initialize()
    for name in ("env", "client", "read"):
        monkeypatch.setattr(providers, name, lambda *a, **kw: pytest.fail("unexpected provider"))


@pytest.mark.parametrize("short", [False, True])
def test_gap_and_catch_up_in_one_cut(monkeypatch, short):
    s = Example(("NZDUSD",), short=short)
    monkeypatch.setattr(providers, "now", lambda: s.now)
    s.setup()
    paper_session.start(s.config)
    s.warm()
    key = s.ids["NZDUSD"]
    s.step("reserve")
    s.tick()
    assert s.step("enter")["results"][key]["status"] == "OPEN"
    stream = s.groups[0]["stream_id"]
    generation, cursor = s.books[stream]
    s.now += 500
    gap = rolling._gap([{"identity": key}], s.now, "SOURCE_UNAVAILABLE")
    stream_store.append(stream, "1" * 32, generation, expected_cursor=cursor, cursor=cursor, rows=gap)
    lost = s.now
    s.now += 500
    s.append([(lost, s.prices)], received_ms=s.now)
    cut = s.step("same-clock")
    assert cut["results"][key]["status"] == "EXIT_WAIT"
    assert not paper_ledger.audit("example")["episodes"]
    s.tick()
    assert s.step("fresh")["results"][key]["status"] == "CLOSED"
    assert len(paper_ledger.audit("example")["episodes"]) == 1
