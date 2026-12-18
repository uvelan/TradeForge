"""Local synthetic publications only. No feeds, provider credentials or terminal."""
from fastapi import HTTPException
import pytest

from research_backend.app import db
from research_backend.app.markets import feature_cache as cache, providers, store
from research_backend.app.markets import stream_store as streams

BASE = 1_800_000_000_000
STREAM, OWNER, A, B, SOURCE = "e"*64, "f"*32, "1"*64, "2"*64, "3"*64


@pytest.fixture
def clock(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "synthetic.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
    now = [BASE+180000]
    monkeypatch.setattr(providers, "now", lambda: now[0])
    for name in ("client", "env", "read"):
        monkeypatch.setattr(providers, name, lambda *a, **kw: pytest.fail("Unexpected feed"))
    streams.claim(STREAM, OWNER, max_rows=3)
    return now


def quote(t, price=1000, ordinal=0, identity=A, received=None, **extra):
    return dict(kind="QUOTE", identity=identity, ordinal=ordinal, source_id=SOURCE,
                observed_ms=BASE+t, received_ms=BASE+(t if received is None else received),
                bid=price, ask=price+2) | extra


def gap(t, reason="RECONNECT", identity=A, **extra):
    return dict(kind="GAP", identity=identity, ordinal=0, reason=reason,
                observed_ms=BASE+t, received_ms=BASE+t) | extra


def publish(rows, cursor=180000):
    old = streams.status(STREAM)
    return streams.append(STREAM, OWNER, old["generation"], expected_cursor=old["cursor"],
                          cursor=BASE+cursor, rows=rows)


def read(identity=A, at=180000, **kw):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return cache.read(conn, STREAM, identity, at_ms=BASE+at, **kw)


def test_ordered_both_sides_ordinal_and_identity_no_lookahead(clock):
    rows = [quote(100, 9), quote(100, 10, 1), quote(101, 7), quote(102, 8),
            quote(61000, identity=B), quote(63000)]
    saved = publish(rows, 63001)
    absent = read(at=179999)
    assert absent["seq"] == absent["quote_seq"] == absent["last_gap_seq"] == 0
    assert not absent["bars"] and absent["observed_ms"] is absent["received_ms"] is absent["source_id"] is None
    first = read(through=1)
    assert first["cursor"] == 0 and first["checkpoint"] is None and first["bid"] == 9
    assert read(through=2)["bid"] == 10
    # A later quote on another identity is not evidence of completion.
    assert read(through=5)["bars"][0]["reason"] == "WAIT_QUOTE"
    point = read()
    assert point["published_ms"] == clock[0] and point["quote_seq"] == point["seq"] == 6
    assert point["received_ms"] == point["observed_ms"] == BASE+63000
    assert point["generation"] == 1 and point["checkpoint"] == saved["checkpoint"]
    old, active = point["bars"]
    assert old["start_ms"] == BASE and old["end_ms"] == BASE+60000 and old["closed"]
    assert old["count"] == 4 and old["source_id"] == point["source_id"] == SOURCE
    assert old["bid"] == dict(open=9, low=7, high=10, close=8)
    assert old["ask"] == dict(open=11, low=9, high=12, close=10)
    assert active["count"] == 1 and not active["closed"]
    assert read(B)["quote_seq"] == 5
    assert read(minutes=2)["bars"] == []  # no carries or fabricated empty minutes


def test_identical_clock_duplicate_cursor_and_exact_publication_cut(clock):
    first = publish([quote(1), quote(61000)], 61999)
    old = read()
    assert old["bars"][0]["reason"] == "WAIT_OVERLAP"
    later = publish([quote(61000)], 62000)
    assert later["seq"] == first["seq"] and later["duplicates"] == 1
    assert read()["bars"][0]["closed"]
    assert read(checkpoint=first["checkpoint"]) == old
    with pytest.raises(HTTPException):
        read(checkpoint="0"*64)


def test_late_and_revision_reprice_extremes_and_marks_only_from_publication(clock):
    publish([quote(10, 50), quote(20, 90), quote(30, 80), quote(61000, 120)])
    prefix = read()
    clock[0] += 100
    publish([quote(5, 70, received=100000), quote(20, 60, received=100000),
             quote(61000, 110, received=120000)])
    assert read() == prefix == read(at=180100, through=4)
    fifth = read(at=180100, through=5)
    assert fifth["bars"][0]["bid"]["open"] == 70 and fifth["bars"][0]["count"] == 4
    assert fifth["bid"] == 120 and fifth["bars"][0]["bid"]["high"] == 90
    full = read(at=180100)
    old, active = full["bars"]
    assert old["bid"] == dict(open=70, high=80, low=50, close=80)
    assert old["revised"] and old["late"] and old["count"] == 4
    assert active["bid"]["close"] == full["bid"] == 110 and full["quote_seq"] == 7
    assert full["received_ms"] == BASE+120000 and full["published_ms"] == clock[0]
    publish([quote(5, 100, received=130000), quote(5, 65, received=140000)])
    assert read(at=180100)["bars"][0]["bid"] == dict(open=65, high=80, low=50, close=80)
    assert read(at=180100, through=7) == full


def test_half_open_gaps_quiet_poll_and_degraded_transport(clock):
    publish([quote(0), gap(1000, "NO_TICKS", start_ms=BASE+1, end_ms=BASE+1000),
             gap(50000, identity=B), quote(62000), quote(123000)])
    assert all(b["closed"] for b in read()["bars"][:2])
    assert read(B)["last_gap_seq"] == 3 and not read()["gaps"]
    publish([gap(130000, start_ms=BASE+1000, end_ms=BASE+60000)])
    first, second, _ = read()["bars"]
    assert first["gap"] and not first["closed"] and first["reason"] == "GAP"
    assert second["closed"] and not second["gap"]
    assert read(minutes=1)["last_gap_seq"] == 6
    publish([gap(140000, "FUTURE", received_ms=BASE+135000)])
    assert read()["bars"][-1]["gap"]
    old = read(at=10_000_000, minutes=1)
    assert not old["bars"] and old["last_gap"] == old["gaps"][-1]
    assert old["last_gap_seq"] == 7 and old["observed_ms"] == BASE+123000


def test_no_anonymous_mixing_and_no_borrowing_marks(clock):
    raw = quote(20, 9000)
    raw.pop("source_id")
    publish([raw])
    assert read()["source_id"] is None and read()["bars"][0]["reason"] == "NO_SOURCE"
    publish([quote(21, 600), quote(63000)])
    bar = read()["bars"][0]
    assert bar["count"] == 1 and bar["bid"]["high"] == 600 and bar["reason"] == "NO_SOURCE"
    assert not read(B)["bars"] and read(B)["source_id"] is None
    with pytest.raises(HTTPException):
        publish([quote(65000, source_id="a"*64)])


def test_new_generation_does_not_refresh_old_marks(clock):
    publish([quote(1)])
    streams.release(STREAM, OWNER, 1)
    clock[0] += 1
    assert streams.claim(STREAM, OWNER)["generation"] == 2
    assert read(at=180001)["generation"] == 1
    publish([gap(70000)])
    assert read(at=180001)["generation"] == 2 and read(at=180001)["last_gap_seq"] == 2


def test_bounded_legacy_replay_matches_indexed_prefixes(clock, monkeypatch):
    original = cache.update
    rows = [quote(0), quote(10), gap(500), quote(62000)]
    with monkeypatch.context() as patch:
        patch.setattr(cache, "update", lambda *_: None)
        first = publish(rows, 63000)
    assert cache.update is original
    publish([quote(0, 1100, received=80000), quote(125000)])
    snapshot = read()
    assert snapshot["bars"][0]["bid"]["high"] == 1100 and snapshot["last_gap_seq"] == 3
    assert read(through=5)["observed_ms"] == BASE+62000
    assert read(checkpoint=first["checkpoint"])["bars"][0]["bid"]["high"] == 1000
    assert read(through=2)["cursor"] == 0 and read(through=2)["seq"] == 2
    monkeypatch.setattr(cache, "LEGACY_ROWS", 5)
    with pytest.raises(HTTPException) as err:
        read()
    assert err.value.status_code == 409 and "new capture" in err.value.detail


def test_many_minutes_bounded_reads_without_raw_replay(clock, monkeypatch):
    clock[0] = BASE+601*60000
    streams.claim(STREAM, OWNER)
    rows = [quote(i*60000, 1000+i) for i in range(601)]
    publish(rows, 601*60000)
    monkeypatch.setattr(cache.proof, "blocks", lambda *_: pytest.fail("Unexpected raw replay"))
    publish([quote(600*60000+1)], 601*60000)
    saved = read(at=601*60000, minutes=cache.MAX_MINUTES)
    assert [b["bid"]["open"] for b in saved["bars"]] == list(range(1000, 1601))
    assert len(read(at=601*60000, minutes=101)["bars"]) == 100
    with pytest.raises(HTTPException):
        read(minutes=cache.MAX_MINUTES+1)


@pytest.mark.parametrize("damage", ["missing", "rolled_back"])
def test_corrupt_pointer_rejected_in_read_and_append(clock, damage):
    publish([quote(0)])
    key = cache.PREFIX+STREAM
    first = db.one("SELECT payload FROM desk_policy WHERE key=?", (key,))["payload"]
    publish([quote(62000)])
    with db.transaction() as conn:
        if damage == "missing":
            conn.execute("DELETE FROM desk_policy WHERE key=?", (key,))
        else:
            conn.execute("UPDATE desk_policy SET payload=? WHERE key=?", (first, key))
    for action in (read, lambda: publish([quote(124000)])):
        with pytest.raises(HTTPException) as err:
            action()
        assert err.value.status_code == 409
    assert streams.status(STREAM)["seq"] == 2


def test_rollback_together_with_recorder(clock, monkeypatch):
    publish([quote(0)])
    old = read()
    original = cache.update

    def raising(*args):
        original(*args)
        raise RuntimeError("Injected failure after projection")

    monkeypatch.setattr(cache, "update", raising)
    with pytest.raises(RuntimeError):
        publish([quote(60000)])
    assert read() == old and streams.status(STREAM)["seq"] == 1


def test_every_intra_batch_cut_matches_independent_stream_replay(clock):
    publish([quote(1000), gap(2000), quote(3000), quote(61500)], 61999)
    publish([quote(61500)], 62000)
    publish([quote(500, 980, received=70000), quote(1000, 1020, received=71000),
             quote(61500, 1040, received=72000), gap(80000), quote(125000)])
    clock[0] += 5
    state = publish([quote(1000, 1050, received=130000), quote(126000, 1030, received=130000)])
    with db.transaction() as conn:
        conn.execute("BEGIN")
        for at in (clock[0]-5, clock[0]):
            for through in range(state["seq"]+1):
                point = cache.read(conn, STREAM, A, at_ms=at, through=through)
                assert point == cache._legacy(conn, state, A, at, through, BASE, None)


def test_invalid_historical_minute_digest_refuses_the_snapshot(clock):
    publish([quote(0), quote(63000)])
    with db.transaction() as conn:
        key = cache._key("bar", STREAM, A, BASE)
        conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", ("0"*64, key, clock[0], "{}"))
    with pytest.raises(HTTPException) as err:
        read()
    assert err.value.status_code == 409
