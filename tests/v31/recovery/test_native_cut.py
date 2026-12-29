import pytest

from research_backend.app import db, paper_desk, paper_ledger, paper_session
from research_backend.app.markets import providers, rolling, stream_store
from research_backend.tests import test_paper_runtime as runtime
from scripts.paper_example import Example


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "bridge.db")
    db.initialize()
    for name in ("env", "client", "read"):
        monkeypatch.setattr(providers, name, lambda *a, **kw: pytest.fail("unexpected provider"))


def opened(monkeypatch, short):
    s = Example(("NZDUSD",), short=short)
    monkeypatch.setattr(providers, "now", lambda: s.now)
    s.setup()
    paper_session.start(s.config)
    s.warm()
    key = s.ids["NZDUSD"]
    s.step("reserve")
    s.tick()
    assert s.step("enter")["results"][key]["status"] == "OPEN"
    return s, key


def loss(s, key):
    stream = s.groups[0]["stream_id"]
    generation, cursor = s.books[stream]
    s.now += 500
    gap = rolling._gap([{"identity": key}], s.now, "SOURCE_UNAVAILABLE")
    stream_store.append(stream, "1" * 32, generation, expected_cursor=cursor, cursor=cursor, rows=gap)
    return s.now


@pytest.mark.parametrize("short", [False, True])
def test_gap_and_catch_up_in_one_cut(monkeypatch, short):
    s, key = opened(monkeypatch, short)
    lost = loss(s, key)
    s.now += 500
    s.append([(lost, s.prices)], received_ms=s.now)
    cut = s.step("same-clock")
    assert cut["results"][key]["status"] == "EXIT_WAIT"
    assert not paper_ledger.audit("example")["episodes"]
    s.tick()
    assert s.step("fresh")["results"][key]["status"] == "CLOSED"
    assert len(paper_ledger.audit("example")["episodes"]) == 1


@pytest.mark.parametrize("short", [False, True])
@pytest.mark.parametrize("interleaved", [False, True])
def test_second_loss_requires_a_strictly_later_quote(monkeypatch, short, interleaved):
    s, key = opened(monkeypatch, short)
    first = loss(s, key)
    if interleaved:
        assert s.step("missing")["results"][key]["status"] == "UNPRICED"
        s.now += 300
        assert s.step("still-missing")["results"][key]["status"] == "UNPRICED"
    s.now = first + 500
    s.append([(first if interleaved else first + 250, s.prices)], received_ms=s.now)
    if interleaved:
        assert s.step("wait")["results"][key]["status"] == "EXIT_WAIT"
    second = loss(s, key)
    s.now += 500
    s.append([(second, s.prices)], received_ms=s.now)
    assert s.step("second-loss")["results"][key]["status"] == "EXIT_WAIT"
    assert s.step("poll-again")["results"][key]["status"] == "EXIT_WAIT"
    assert not paper_ledger.audit("example")["episodes"]
    slot = paper_session.latest("example")["slots"][key]
    assert slot["unpriced_ms"] == first and slot["last_loss_ms"] == second
    s.now += 100
    s.append([(second + 1, s.prices)], received_ms=s.now)
    closed = s.step("after-second-loss")
    assert closed["results"][key]["status"] == "CLOSED"
    assert not {"unpriced_ms", "last_loss_ms"}.intersection(closed["slots"][key])
    episode, = paper_ledger.audit("example")["episodes"]
    assert episode["closed_ms"] == second + 1


def test_unfenced_runtime_checkpoints_new_loss_while_exit_wait_is_unchanged(monkeypatch):
    s = runtime.prepare(monkeypatch, symbols=("NZDUSD",))
    key = s.ids["NZDUSD"]
    s.tick({"NZDUSD": 110035})
    assert runtime.refresh(s)[0]["status"] == "RESERVED"
    s.tick({"NZDUSD": 110035})
    assert runtime.refresh(s)[0]["status"] == "OPEN"
    for _ in range(2):
        boundary = loss(s, key)
        s.now += 500
        s.append([(boundary, s.prices)], received_ms=s.now)
        assert runtime.refresh(s)[0]["status"] == "EXIT_WAIT"
        last = paper_session.latest(paper_desk.FX)
        assert last["slots"][key]["last_loss_ms"] == boundary
        assert runtime.refresh(s)[0]["status"] == "EXIT_WAIT"
        assert paper_session.latest(paper_desk.FX)["receipt"] == last["receipt"]
    s.tick()
    assert runtime.refresh(s)[0]["status"] == "CLOSED"
    assert len(paper_ledger.audit(paper_desk.FX)["episodes"]) == 1


def test_missing_view_polls_do_not_move_the_loss_boundary(monkeypatch):
    s, key = opened(monkeypatch, short=False)
    first = loss(s, key)
    for index in range(3):
        receipt = s.step(f"missing-{index}")
        assert receipt["results"][key]["status"] == "UNPRICED"
        slot = receipt["slots"][key]
        assert slot["unpriced_ms"] == slot["last_loss_ms"] == first
        s.now += 200
    s.append([(first + 1, s.prices)], received_ms=s.now)
    assert s.step("after-first-loss")["results"][key]["status"] == "CLOSED"
