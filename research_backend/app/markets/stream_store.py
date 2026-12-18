"""Transactional rolling stream. A storage lease is never a permission to trade."""
import re

from .. import db
from . import providers, stream_integrity as proof
from .contracts import canonical, check, digest

LEASE_MS = 45_000
MAX_ROWS = 50_000
SEGMENT_MS = 28_800_000
BLOCK_ROWS = 512
MAX_INT = 2**53 - 1
EXTRAS = {"broker_ms", "volume", "last", "flags", "buy_qty", "sell_qty"}
FIELDS = EXTRAS | {"identity", "kind", "observed_ms", "received_ms", "ordinal",
                   "bid", "ask", "reason", "source_id", "start_ms", "end_ms"}


def _number(n, minimum=0, maximum=MAX_INT):
    check(type(n) is int and minimum <= n <= maximum, "Invalid stream integer")
    return n


def _hex(value, length=64):
    check(isinstance(value, str) and len(value) == length and re.fullmatch("[0-9a-f]+", value),
          "Invalid stream identifier")
    return value


def _validate(row, now):
    check(isinstance(row, dict) and row.keys() <= FIELDS, "Invalid stream row")
    _hex(row.get("identity"))
    if "source_id" in row:
        _hex(row["source_id"])
    for name in ("ordinal", "observed_ms", "received_ms"):
        _number(row.get(name))
    check(row["received_ms"] <= now, "Future stream receipt")
    for name in EXTRAS:
        if row.get(name) is not None:
            _number(row[name], 0, 10**12 if name == "last" else MAX_INT)
    if row.get("kind") == "GAP":
        if "start_ms" in row or "end_ms" in row:
            _number(row.get("end_ms"), _number(row.get("start_ms")) + 1, now)
        check(isinstance(row.get("reason"), str) and re.fullmatch("[A-Z][A-Z0-9_]{0,63}", row["reason"]),
              "Missing or invalid gap code")
        check(row.get("bid") is None and row.get("ask") is None, "A gap cannot supply a quote")
        row = dict(row, bid=None, ask=None)
    else:
        check(row.get("kind") == "QUOTE" and not {"reason", "start_ms", "end_ms"} & row.keys(),
              "Expected quote or gap")
        bid = _number(row.get("bid"), 1, 10**12)
        _number(row.get("ask"), bid, 10**12)
        check(row["observed_ms"] <= row["received_ms"], "Invalid quote clock")
    return dict(row)


def _new(stream, max_rows, segment_ms):
    return dict(stream_id=stream, source_id=None, max_rows=max_rows, segment_ms=segment_ms,
                cursor=0, seq=0, segments=0, segment_rows=0, segment_start_ms=None, batches=0,
                gaps=0, duplicates=0, revisions=0, watermarks={}, last_ordinals={},
                last_received_ms=None, head=None, checkpoint=None, generation=0,
                owner=None, heartbeat_ms=0, expires_ms=0)


def _load(conn, stream, *, optional=False):
    row = conn.execute("SELECT payload FROM desk_policy WHERE key=?",
                       (proof.PREFIX + _hex(stream),)).fetchone()
    checkpoint, evidence = proof.last_checkpoint(conn, stream)
    if not row:
        proof.require(not checkpoint)
        check(optional, "Stream not found", 404)
        return None
    saved = proof.unpack(row[0])
    state = saved.get("state")
    proof.require(isinstance(state, dict) and state.get("stream_id") == stream
                  and saved.get("checksum") == digest(state) and checkpoint == state.get("checkpoint"))
    if checkpoint:
        proof.require(evidence["progress"] == proof.progress(state))
    else:
        proof.require(state["seq"] == state["batches"] == state["cursor"] == 0)
    return state


def _save(conn, state):
    conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",
                 (proof.PREFIX + state["stream_id"], canonical(dict(state=state, checksum=digest(state)))))


def _active(state, now):
    return state["owner"] is not None and state["heartbeat_ms"] <= now < state["expires_ms"]


def _public(state, now):
    return dict(state, active=_active(state, now))


def _guard(conn, guard):
    if guard is not None:
        check(guard(conn) is not False, "Stream plan no longer authorized", 409)


def _fence(state, owner, generation, now):
    check(state["owner"] == _hex(owner, 32) and state["generation"] == _number(generation, 1)
          and _active(state, now), "Stream lease expired or replaced", 409)


def _renew(conn, state, now):
    state.update(heartbeat_ms=now, expires_ms=now + LEASE_MS)
    _save(conn, state)
    return _public(state, now)


def claim(stream_id, owner, *, max_rows=MAX_ROWS, segment_ms=SEGMENT_MS, guard=None):
    """Segment bounds are frozen at first claim and persist across restarts."""
    _hex(owner, 32)
    _number(max_rows, 1, MAX_ROWS)
    _number(segment_ms, 1, SEGMENT_MS)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _guard(conn, guard)
        state = _load(conn, stream_id, optional=True) or _new(stream_id, max_rows, segment_ms)
        now = providers.now()
        check(state["heartbeat_ms"] <= now, "Stream clock moved backwards", 409)
        check(max_rows in (MAX_ROWS, state["max_rows"]) and segment_ms in (SEGMENT_MS, state["segment_ms"]),
              "Stream segment limits are pinned", 409)
        if _active(state, now):
            check(state["owner"] == owner, "Another worker owns this stream", 409)
        else:
            state.update(generation=state["generation"] + 1, owner=owner)
        return _renew(conn, state, now)


def heartbeat(stream_id, owner, generation, *, guard=None):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _guard(conn, guard)
        state = _load(conn, stream_id)
        now = providers.now()
        _fence(state, owner, generation, now)
        return _renew(conn, state, now)


def release(stream_id, owner, generation):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        state = _load(conn, stream_id)
        check(state["owner"] == _hex(owner, 32) and state["generation"] == _number(generation, 1),
              "Stream lease replaced", 409)
        now = providers.now()
        state.update(owner=None, expires_ms=now)
        _save(conn, state)
        return _public(state, now)


def status(stream_id):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return _public(_load(conn, stream_id), providers.now())


def _advance(state, row, prior):
    identity, observed, ordinal = row["identity"], row["observed_ms"], row["ordinal"]
    last = (state["watermarks"].get(identity, -1), state["last_ordinals"].get(identity, -1))
    check(identity in state["watermarks"] or row["kind"] == "GAP" or len(state["watermarks"]) < 4,
          "Too many stream identities")
    received = row["received_ms"]
    check(state["last_received_ms"] is None or received >= state["last_received_ms"],
          "Reordered stream receipt", 409)
    state["last_received_ms"] = received
    if (state["segment_rows"] >= state["max_rows"] or state["segment_start_ms"] is None
            or received - state["segment_start_ms"] >= state["segment_ms"]):
        state.update(segments=state["segments"] + 1, segment_start_ms=received, segment_rows=0)
    state["segment_rows"] += 1
    state["seq"] += 1
    row.update(seq=state["seq"], late=bool(prior or (observed, ordinal) < last))
    if row["kind"] == "GAP":
        state["gaps"] += 1
    else:
        if prior:
            row.update(kind="REVISION", previous_seq=prior["seq"])
            state["revisions"] += 1
        if (observed, ordinal) > last:
            state["watermarks"][identity] = observed
            state["last_ordinals"][identity] = ordinal


def _blocks(conn, state, stamp, rows):
    stream = state["stream_id"]
    slots = [proof.occurrence(stream, row) for row in rows]
    latest = proof.latest(conn, slots)
    block = None
    for row, slot in zip(rows, slots, strict=True):
        source = row.get("source_id")
        if source and state["source_id"] is None:
            state["source_id"] = source
        check(source == state["source_id"] or (source is None and row["kind"] == "GAP"),
              "Source changed. Bind a new stream", 409)
        prior = latest.get(slot)
        if prior and prior["fingerprint"] == proof.value_hash(row):
            state["duplicates"] += 1
            continue
        check(not prior or row["kind"] != "GAP", "Conflicting gap evidence", 409)
        _advance(state, row, prior)
        latest[slot] = proof.point(row)
        if block and (len(block["rows"]) == BLOCK_ROWS or block["segment"] != state["segments"]):
            proof.write_block(conn, state, stamp, block)
            block = None
        if not block:
            block = dict(previous=state["head"], generation=state["generation"], segment=state["segments"],
                         start_cursor=state["cursor"], end_cursor=state["cursor"], first_seq=row["seq"],
                         segment_start_ms=state["segment_start_ms"], rows=[])
        block["rows"].append(row)
        block["last_seq"] = row["seq"]
    if block:
        return block


def append(stream_id, owner, generation, *, expected_cursor, cursor, rows, guard=None, transition=None):
    """Publish the blocks, occurrence index, source cursor and checkpoint in one transaction."""
    _number(cursor, _number(expected_cursor))
    check(isinstance(rows, list) and len(rows) <= MAX_ROWS, "Unexpected stream batch")
    check(rows or expected_cursor == cursor, "Record an explicit gap before advancing without observations")
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _guard(conn, guard)
        state = _load(conn, stream_id)
        stamp = providers.now()
        _fence(state, owner, generation, stamp)
        check(expected_cursor == state["cursor"], "Stream cursor changed", 409)
        batch = [_validate(row, stamp) for row in rows]
        previous_segments = state["segments"]
        block = _blocks(conn, state, stamp, batch)
        if block:
            block["end_cursor"] = cursor
            proof.write_block(conn, state, stamp, block)
            proof.index_points(conn, stream_id, stamp, (row for row in batch if "seq" in row))
        state.update(cursor=cursor, batches=state["batches"]+1)
        checkpoint = dict(previous=state["checkpoint"], generation=generation, start_cursor=expected_cursor,
                          received=len(batch), progress=proof.progress(state))
        state["checkpoint"] = proof.insert(conn, proof.PREFIX + "cursor/" + stream_id, stamp, checkpoint)
        from . import feature_cache
        feature_cache.update(conn,state,batch,stamp)
        if transition:
            transition(conn,state,batch,stamp,previous_segments)
        _guard(conn, guard)
        end = providers.now()
        check(end >= stamp, "Stream clock moved backwards", 409)
        _fence(state, owner, generation, end)
        return _renew(conn, state, end)


def replay(stream_id, after=0, limit=1000):
    _number(after)
    _number(limit, 1, MAX_ROWS)
    with db.transaction() as conn:
        conn.execute("BEGIN")
        state = _load(conn, stream_id)
        check(after <= state["seq"], "Cursor beyond stream sequence", 409)
        rows = []
        for _, block in proof.blocks(conn, state, after, limit):
            rows.extend(row for row in block["rows"] if row["seq"] > after)
        return rows[:limit]


def _audit_block(conn, current, block, stamp):
    stream, rows = current["stream_id"], block["rows"]
    slots = [proof.occurrence(stream, row) for row in rows]
    prior = proof.latest(conn, slots, before=block["first_seq"])
    for recorded, slot in zip(rows, slots, strict=True):
        raw = {k: v for k, v in recorded.items() if k in FIELDS}
        if raw["kind"] == "REVISION":
            raw["kind"] = "QUOTE"
        row = _validate(raw, stamp)
        previous = prior.get(slot)
        proof.require(not previous or (raw["kind"] == "QUOTE"
                      and previous["fingerprint"] != proof.value_hash(row)))
        _advance(current, row, previous)
        proof.require(recorded == row and block["segment"] == current["segments"]
                      and block["segment_start_ms"] == current["segment_start_ms"])
        prior[slot] = proof.point(recorded)


def audit(stream_id):
    """Rebuild every committed prefix with bounded memory and no writes or source reads."""
    with db.transaction() as conn:
        conn.execute("BEGIN")
        state = _load(conn, stream_id)
        current = _new(stream_id, state["max_rows"], state["segment_ms"])
        blocks = proof.blocks(conn, state)
        kind = proof.PREFIX + "cursor/" + stream_id
        for _, pin, _, stamp, raw in proof.reports(conn, [kind]):
            checkpoint = proof.checked(pin, kind, raw)
            end = checkpoint["progress"]
            proof.require(checkpoint["previous"] == current["checkpoint"]
                          and checkpoint["start_cursor"] == current["cursor"] <= end["cursor"]
                          and current["generation"] <= checkpoint["generation"] <= state["generation"]
                          and current["source_id"] in (None, end["source_id"]))
            added = end["seq"] - current["seq"]
            proof.require(0 <= added <= checkpoint["received"] <= MAX_ROWS)
            while current["seq"] < end["seq"]:
                pair = next(blocks, None)
                proof.require(pair)
                head, block = pair
                final = block["last_seq"] == end["seq"]
                proof.require(block["generation"] == checkpoint["generation"]
                              and block["start_cursor"] == current["cursor"]
                              and block["end_cursor"] == (end["cursor"] if final else current["cursor"])
                              and all(r.get("source_id") in (None, end["source_id"]) for r in block["rows"]))
                _audit_block(conn, current, block, stamp)
                current["head"] = head
            current.update(cursor=end["cursor"], batches=current["batches"]+1, checkpoint=pin,
                           duplicates=current["duplicates"]+checkpoint["received"]-added,
                           generation=checkpoint["generation"], source_id=end["source_id"])
            proof.require(proof.progress(current) == end)
        proof.require(next(blocks, None) is None and current["checkpoint"] == state["checkpoint"])
        return _public(state, providers.now())
