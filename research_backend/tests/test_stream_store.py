"""Synthetic streams. No terminals, sockets, providers or live archives."""
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException
import pytest

from research_backend.app import db
from research_backend.app.markets import providers, store
from research_backend.app.markets import stream_integrity as proof, stream_store as streams

STREAM = "a" * 64
OWNER = "b" * 32
PEER = "c" * 32
SOURCE = "d" * 64
BASE = 1_790_000_000_000


@pytest.fixture
def clock(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "synthetic.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
    now = [BASE + 100000]
    monkeypatch.setattr(providers, "now", lambda: now[0])
    for name in ("client", "env", "read"):
        monkeypatch.setattr(providers, name, lambda *a, **kw: pytest.fail("Unexpected feed"))
    return now


def quote(i, **changes):
    return dict(identity="0"*64, source_id=SOURCE, observed_ms=BASE+i,
                received_ms=BASE+i+1, ordinal=0, bid=120000, ask=120001, kind="QUOTE") | changes


def gap(i, **changes):
    return dict(identity="0"*64, observed_ms=BASE+i, received_ms=BASE+i+1, ordinal=0, bid=None,
                ask=None, kind="GAP", reason="PROVIDER_OFFLINE") | changes


def publish(rows, cursor, before=0, owner=OWNER, generation=1, **kwargs):
    return streams.append(STREAM, owner, generation, expected_cursor=before, cursor=cursor,
                          rows=rows, **kwargs)


def test_parallel_claim_expires_and_fences_old_owner(clock):
    def contend(owner):
        try:
            return streams.claim(STREAM, owner)
        except HTTPException as exc:
            assert exc.status_code == 409
    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(contend, [OWNER, PEER]))
    one, = [result for result in outcomes if result]
    assert one["active"] and one["generation"] == 1 and one["seq"] == one["cursor"] == 0
    assert streams.claim(STREAM, one["owner"])["generation"] == 1
    assert streams.claim("e"*64, PEER)["active"]
    clock[0] += streams.LEASE_MS-1
    refreshed = streams.heartbeat(STREAM, one["owner"], 1)
    clock[0] = refreshed["expires_ms"]
    assert not streams.status(STREAM)["active"]
    next_owner = streams.claim(STREAM, PEER)
    assert next_owner["generation"] == 2
    for fn in (streams.heartbeat, streams.release):
        with pytest.raises(HTTPException):
            fn(STREAM, one["owner"], 1)
    with pytest.raises(HTTPException):
        publish([quote(1)], 2, owner=one["owner"])
    assert not streams.release(STREAM, PEER, 2)["active"]


def test_four_symbols_segment_rotation_and_restart_preserve_flat_replay(clock):
    rows = [quote(i, identity=str(i % 4)*64) for i in range(20)]
    streams.claim(STREAM, OWNER, max_rows=4)
    plain = "e"*64
    streams.claim(plain, OWNER)
    streams.append(plain, OWNER, 1, expected_cursor=0, cursor=55, rows=rows)
    publish(rows[:7], 15)
    streams.release(STREAM, OWNER, 1)
    resumed = streams.claim(STREAM, PEER)
    assert (resumed["generation"], resumed["cursor"], resumed["seq"]) == (2, 15, 7)
    state = publish(rows[5:], 55, 15, PEER, 2)
    assert (state["segments"], state["seq"], state["duplicates"]) == (5, 20, 2)
    assert state["watermarks"] == {str(i)*64: BASE+16+i for i in range(4)}
    expected = streams.replay(plain)
    assert streams.replay(STREAM) == expected
    assert streams.replay(STREAM, 20) == []
    assert streams.replay(STREAM, 3, 9) == expected[3:12]
    assert [r["seq"] for r in expected] == list(range(1, 21))
    assert not any("seq" in row for row in rows)
    assert streams.audit(STREAM) == streams.status(STREAM) == state
    with db.transaction() as conn:
        blocks = list(proof.blocks(conn, state))
    assert len(blocks) == 6
    assert [b["end_cursor"] for _, b in blocks] == [0, 15, 15, 15, 15, 55]
    assert blocks[-1][0] == state["head"]


def test_time_rotation_dedup_revisions_late_rows_and_explicit_gaps(clock):
    streams.claim(STREAM, OWNER, segment_ms=10)
    publish([quote(0), quote(0, ordinal=1), quote(9)], 10)
    prefix = streams.replay(STREAM)
    assert streams.status(STREAM)["segments"] == 1
    publish([quote(0), quote(0, received_ms=BASE+11), quote(5, received_ms=BASE+11),
             gap(10), quote(10), quote(0, received_ms=BASE+12, ask=120002)], 20, 10)
    same = quote(0, received_ms=BASE+13, ask=120002)
    publish([same, gap(10, received_ms=BASE+13)], 20, 20)
    publish([quote(0, received_ms=BASE+14, ask=120003)], 21, 20)
    actual = streams.replay(STREAM)
    assert actual[:3] == prefix
    assert [r["kind"] for r in actual[3:]] == ["QUOTE", "GAP", "QUOTE", "REVISION", "REVISION"]
    assert actual[3]["late"] and actual[6]["late"]
    assert actual[6]["previous_seq"] == 1 and actual[7]["previous_seq"] == 7
    state = streams.audit(STREAM)
    assert state["watermarks"]["0"*64] == BASE+10
    assert state["segments"] == 2 and state["duplicates"] == 4 and state["gaps"] == 1
    assert state["revisions"] == 2


def test_source_pinning_and_gap_range_is_independent_of_provider_cursor(clock):
    streams.claim(STREAM, OWNER)
    bounded = gap(50, reason="WINDOW_BOUNDARY", start_ms=BASE, end_ms=BASE+50)
    assert publish([bounded], 500)["source_id"] is None
    assert publish([quote(51)], 501, 500)["source_id"] == SOURCE
    streams.release(STREAM, OWNER, 1)
    next_state = streams.claim(STREAM, PEER)
    assert next_state["source_id"] == SOURCE
    with pytest.raises(HTTPException):
        publish([quote(52, source_id="e"*64)], 502, 501, PEER, 2)
    with pytest.raises(HTTPException):
        publish([gap(53, source_id="e"*64)], 502, 501, PEER, 2)
    publish([gap(55, reason="CLOCK_INVALID", observed_ms=BASE+200000)], 501, 501, PEER, 2)
    assert streams.audit(STREAM)["seq"] == 3
    assert streams.replay(STREAM)[0]["end_ms"] == BASE+50


@pytest.mark.parametrize("bad", [
    quote(4, ordinal=True), quote(4, ask=1), quote(4, observed_ms=BASE+9),
    quote(4, received_ms=BASE+100001), quote(4, token="private"),
    gap(4, bid=1), gap(4, reason="secret data"), gap(4, start_ms=0),
    gap(4, start_ms=7, end_ms=7), quote(4, start_ms=1, end_ms=3),
])
def test_malformed_rows_and_cursor_jump_are_atomic(clock, bad):
    original = streams.claim(STREAM, OWNER, max_rows=1)
    for rows in ([], [quote(1), quote(2), bad]):
        with pytest.raises(HTTPException):
            publish(rows, 4)
    assert streams.audit(STREAM) == original
    assert not db.rows("SELECT * FROM desk_report")


def test_reordered_new_receipts_and_racing_cursor_guards(clock):
    streams.claim(STREAM, OWNER)
    publish([quote(5)], 10)
    for rows, cursor, expected in (([quote(1)], 11, 10), ([quote(6)], 12, 9), ([quote(7)], 9, 10)):
        with pytest.raises(HTTPException):
            publish(rows, cursor, expected)

    def writer(i):
        try:
            return publish([quote(i)], 20, 10)
        except HTTPException as exc:
            assert exc.status_code == 409

    with ThreadPoolExecutor(2) as pool:
        assert sum(bool(r) for r in pool.map(writer, (7, 8))) == 1
    assert streams.audit(STREAM)["seq"] == 2


def test_operator_guard_and_expiry_rollback_staged_blocks(clock):
    with pytest.raises(HTTPException):
        streams.claim(STREAM, OWNER, guard=lambda conn: False)
    state = streams.claim(STREAM, OWNER, max_rows=1)
    with pytest.raises(HTTPException):
        streams.heartbeat(STREAM, OWNER, 1, guard=lambda conn: False)
    seen = []

    def invalidate(conn):
        seen.append(conn.execute("SELECT count(*) FROM desk_report").fetchone()[0])
        return not seen[-1]

    with pytest.raises(HTTPException):
        publish([quote(1), quote(2)], 5, guard=invalidate)
    assert seen[0] == 0 and seen[-1] > 0
    assert streams.audit(STREAM) == state

    def expire(conn):
        if conn.execute("SELECT count(*) FROM desk_report").fetchone()[0]:
            clock[0] += streams.LEASE_MS

    with pytest.raises(HTTPException):
        publish([quote(1), quote(2)], 5, guard=expire)
    assert not db.rows("SELECT * FROM desk_report")
    assert streams.audit(STREAM)["seq"] == 0


def test_sparse_index_loss_cannot_truncate_replay(clock):
    streams.claim(STREAM, OWNER, max_rows=2)
    publish([quote(i) for i in range(6)], 6)
    with db.transaction() as conn:
        conn.execute("DELETE FROM desk_policy WHERE key=?", (proof.block_key(STREAM, 3),))
    with pytest.raises(HTTPException):
        streams.replay(STREAM)
    with pytest.raises(HTTPException):
        streams.audit(STREAM)


def test_one_large_batch_is_bounded_even_when_one_segment_spans_multiple_pages(clock):
    streams.claim(STREAM, OWNER, max_rows=700)
    rows = [quote(i, buy_qty=4, sell_qty=5, last=120000, volume=i, flags=1, broker_ms=BASE+i)
            for i in range(1605)]
    result = publish(rows, 9000)
    assert result["segments"] == 3 and result["seq"] == len(rows)
    with db.transaction() as conn:
        blocks = list(proof.blocks(conn, result))
    assert [len(b["rows"]) for _, b in blocks] == [512, 188, 512, 188, 205]
    assert streams.replay(STREAM, 509, 10)[-1]["volume"] == 518
    assert streams.replay(STREAM, 1000, 1000)[-1]["seq"] == len(rows)
    assert streams.audit(STREAM) == result


def test_missing_or_rolled_back_head_does_not_allow_a_new_writer(clock):
    streams.claim(STREAM, OWNER)
    key = proof.PREFIX + STREAM
    obsolete = db.one("SELECT payload FROM desk_policy WHERE key=?", (key,))["payload"]
    publish([quote(1)], 100)
    with db.transaction() as conn:
        conn.execute("UPDATE desk_policy SET payload=? WHERE key=?", (obsolete, key))
    with pytest.raises(HTTPException):
        streams.status(STREAM)
    with db.transaction() as conn:
        conn.execute("DELETE FROM desk_policy WHERE key=?", (key,))
    with pytest.raises(HTTPException):
        streams.claim(STREAM, PEER)


def test_sparse_offsets_and_occurrence_histories_are_paged(clock):
    streams.claim(STREAM, OWNER, max_rows=1)
    state = publish([quote(i) for i in range(139)], 139)
    assert streams.audit(STREAM) == state
    assert streams.replay(STREAM, after=0, limit=1)[0]["seq"] == 1
    assert streams.replay(STREAM, after=4, limit=131)[-1]["seq"] == 135
    second = "f"*64
    streams.claim(second, OWNER)
    versions = [quote(1, ask=120001+i, received_ms=BASE+i+2) for i in range(520)]
    streams.append(second, OWNER, 1, expected_cursor=0, cursor=1, rows=versions)
    streams.append(second, OWNER, 1, expected_cursor=1, cursor=2, rows=[versions[-1]])
    assert streams.replay(second, after=519)[0]["previous_seq"] == 519
    checked = streams.audit(second)
    assert checked["revisions"] == 519 and checked["duplicates"] == 1
