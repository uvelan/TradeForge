"""As-published rolling M1 cache. All writes belong to the recorder transaction.

One immutable head per publication keeps the current minute and mark for each
identity. Only rollover and late changes version historical minutes. Revisions
replay the affected minute's occurrence deltas, never unrelated stream history.
"""
from collections import defaultdict

from . import feature_projection as projection, stream_integrity as proof, stream_store
from .contracts import canonical, check, digest
from .feature_projection import MINUTE, minute, require

PREFIX = "FEATURE_V1/"
MAX_MINUTES = 10_080
LEGACY_ROWS = 50_000
LEGACY_BATCHES = 5_000


def _head_key(stream, n):
    return PREFIX + f"head/{stream}/{n:016d}"


def _key(category, stream, identity, start):
    return PREFIX + f"{category}/{stream}/{identity}/{start:016d}"


def _empty():
    return dict(seq=0, batch=0, cursor=0, stamp=0, checkpoint=None, source=None,
                generation=0, marks={}, active={})


def _head(conn, stream, n):
    if not n:
        return _empty()
    kind = _head_key(stream, n)
    rows = conn.execute("SELECT id,payload FROM desk_report WHERE kind=? LIMIT 2", (kind,)).fetchall()
    require(len(rows) == 1)
    pin, raw = rows[0]
    body = proof.checked(pin, kind, raw)
    require(body["batch"] == n)
    return body


def _current(conn, stream, n, checkpoint):
    # A missing or rolled-back pointer on an indexed stream is not a legacy stream.
    pointer = conn.execute("SELECT payload FROM desk_policy WHERE key=?", (PREFIX+stream,)).fetchone()
    latest = conn.execute("""SELECT kind,id FROM desk_report WHERE kind BETWEEN ? AND ?
        ORDER BY kind DESC LIMIT 1""", (_head_key(stream, 1), _head_key(stream, stream_store.MAX_INT))).fetchone()
    if not latest and not pointer:
        return None if n else _empty()
    require(n and latest and pointer and latest[0] == _head_key(stream, n) and latest[1] == pointer[0])
    head = _head(conn, stream, n)
    require(head["checkpoint"] == checkpoint)
    return head


def _range(conn, lower, upper, stamp, since=0):
    # Ordered, bounded pages even on PostgreSQL drivers with client-side cursors.
    seq = proof.sequence(conn)
    kind, created, last = lower, since, 0
    while True:
        rows = conn.execute(f"""SELECT {seq} AS position_id,id,kind,created,payload FROM desk_report
            WHERE kind BETWEEN ? AND ? AND created BETWEEN ? AND ?
            AND (kind,created,{seq})>(?,?,?) ORDER BY kind,created,{seq} LIMIT 128""",
            (lower, upper, since, stamp, kind, created, last)).fetchall()
        for last, pin, kind, created, raw in rows:
            yield kind, proof.checked(pin, kind, raw)
        if len(rows) < 128:
            return


def _ticks(conn, stream, identity, start, head):
    key = _key("ticks", stream, identity, start)
    for _, body in _range(conn, key, key, head["stamp"]):
        if body["batch"] <= head["batch"]:
            yield from body["ticks"]


def _bars(conn, stream, identity, head, lower, upper):
    first = _key("bar", stream, identity, lower)
    last = _key("bar", stream, identity, upper)
    bars = {}
    for _, body in _range(conn, first, last, head["stamp"]):
        if body["batch"] <= head["batch"]:
            bar = body["bar"]
            bars[bar["start_ms"]] = bar
    current = head["active"].get(identity)
    if current:
        bars[current["start_ms"]] = current
    return bars


def _gaps(conn, stream, identity, head, lower):
    kind = PREFIX + f"gap/{stream}/{identity}"
    # Older gap ranges must end no later than publication. Retain the last
    # pre-window transport failure even when the window itself is entirely empty.
    since = min(lower, head["stamp"])
    older = conn.execute(f"""SELECT id,payload FROM desk_report WHERE kind=? AND created<?
        ORDER BY created DESC,{proof.sequence(conn)} DESC LIMIT 1""", (kind, since)).fetchone()
    if older:
        item = proof.checked(older[0], kind, older[1])
        if item["seq"] <= head["seq"]:
            yield item
    for _, item in _range(conn, kind, kind, head["stamp"], since):
        if item["seq"] <= head["seq"]:
            yield item


def _records(stream, old, head, changes, gaps, conn):
    batch, active = head["batch"], head["active"]
    for identity, item in gaps:
        yield PREFIX + f"gap/{stream}/{identity}", item
    for (identity, start), ticks in sorted(changes.items()):
        previous = active.get(identity)
        current = None
        if previous:
            if previous["start_ms"] < start:
                key = _key("bar", stream, identity, previous["start_ms"])
                yield key, dict(batch=batch, bar=previous)
            elif previous["start_ms"] == start:
                current = previous
            else:
                current = _bars(conn, stream, identity, old, start, start).get(start)
        bar = projection.aggregate(start, head["source"], ticks, current,
                                   lambda: _ticks(conn, stream, identity, start, old))
        if not previous or previous["start_ms"] <= start:
            active[identity] = bar
        else:
            yield _key("bar", stream, identity, start), dict(batch=batch, bar=bar)
        yield _key("ticks", stream, identity, start), dict(batch=batch, ticks=ticks)


def update(conn, state, batch, stamp):
    """No separate commit, provider access, or initial full-history build in the capture path."""
    stream = state["stream_id"]
    pin, evidence = proof.last_checkpoint(conn, stream)
    require(pin == state["checkpoint"] and evidence["progress"] == proof.progress(state))
    old = _current(conn, stream, state["batches"]-1, evidence["previous"])
    if old is None:
        return  # Legacy stream. Its bounded read path verifies original publications.
    require(old["stamp"] <= stamp and old["source"] in (None, state["source_id"]))
    accepted = [r for r in batch if "seq" in r]
    require(old["seq"] + len(accepted) == state["seq"])
    require(all(row["seq"] == old["seq"]+i for i, row in enumerate(accepted, 1)))
    head = dict(batch=state["batches"], seq=state["seq"], cursor=state["cursor"], stamp=stamp,
                generation=state["generation"],
                checkpoint=pin, source=state["source_id"], marks=old["marks"], active=old["active"])
    changes, gaps = projection.split(accepted, stamp, head["marks"])

    def records():
        for kind, value in _records(stream, old, head, changes, gaps, conn):
            yield digest([kind, value]), kind, stamp, canonical(value)

    if accepted:
        # Resolve any revision lookups before starting a PostgreSQL write pipeline.
        conn.executemany("INSERT INTO desk_report VALUES(?,?,?,?)", list(records()))
    key = _head_key(stream, head["batch"])
    ref = proof.insert(conn, key, stamp, head)
    conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)", (PREFIX+stream, ref))


def _cutoff(conn, stream, latest, at, through):
    # A publication may include duplicates only. Its cursor still carries
    # completion evidence. Sequence alone cannot authorize a future publication.
    if latest["stamp"] <= at and latest["seq"] <= through:
        return latest, None
    lo, hi = _empty(), latest
    while hi["batch"] - lo["batch"] > 1:
        candidate = _head(conn, stream, (lo["batch"]+hi["batch"])//2)
        if candidate["stamp"] <= at and candidate["seq"] <= through:
            lo = candidate
        else:
            hi = candidate
    return lo, hi if hi["stamp"] <= at and lo["seq"] < through else None


def _partial(conn, state, identity, old, newer, through, lower, bars):
    # Through may fall inside one atomic publication. Use just those accepted
    # ticks, retaining the previous complete cursor until the batch is visible.
    stream = state["stream_id"]
    rows = (row for _, block in proof.blocks(conn, state, old["seq"], through-old["seq"])
            for row in block["rows"] if old["seq"] < row["seq"] <= through and row["identity"] == identity)
    changes, gaps = projection.split(rows, newer["stamp"], old["marks"])
    for (_, start), ticks in changes.items():
        if start >= lower:
            bars[start] = projection.aggregate(start, newer["source"], ticks, bars.get(start),
                                              lambda: _ticks(conn, stream, identity, start, old))
    return [gap for _, gap in gaps]


def _legacy(conn, state, identity, at, through, lower, checkpoint_limit):
    check(state["seq"] <= LEGACY_ROWS and state["batches"] <= LEGACY_BATCHES,
          "Feature cache requires a new capture", 409)
    stream = state["stream_id"]
    blocks = proof.blocks(conn, state)
    history, marks, gaps = defaultdict(list), {}, []
    seq, cursor, checkpoint, source, stamp, generation = 0, 0, None, None, 0, 0
    kind = proof.PREFIX + "cursor/" + stream
    for _, pin, _, published, raw in proof.reports(conn, [kind]):
        item = proof.checked(pin, kind, raw)
        progress = item["progress"]
        require(item["previous"] == checkpoint and item["start_cursor"] == cursor and stamp <= published)
        if published > at or progress["seq"] > through == seq:
            break
        stop = min(through, progress["seq"])
        while seq < stop:
            pair = next(blocks, None)
            require(pair)
            block = pair[1]
            require(block["first_seq"] == seq+1 and block["last_seq"] <= progress["seq"])
            selected = (r for r in block["rows"] if r["identity"] == identity and r["seq"] <= stop)
            changes, extra = projection.split(selected, published, marks)
            for (_, start), ticks in changes.items():
                if start >= lower:
                    history[start].extend(ticks)
            gaps.extend(g for _, g in extra)
            seq = min(stop, block["last_seq"])
        source, stamp = progress["source_id"], published
        if stop < progress["seq"]:
            break
        cursor, checkpoint, generation = progress["cursor"], pin, item["generation"]
        if checkpoint == checkpoint_limit:
            break
    else:
        require(checkpoint == state["checkpoint"] and seq == state["seq"])
    bars = {start: projection.aggregate(start, source, batch, None, tuple) for start, batch in history.items()}
    return dict(projection.result(seq, cursor, marks.get(identity), bars, gaps, at, lower),
                generation=generation, checkpoint=checkpoint)


def read(conn, stream_id, identity, *, at_ms, through=None, minutes=600, checkpoint=None):
    """Requires the caller's read snapshot. All timestamps and boundaries are integer UTC ms."""
    stream_store._hex(identity)
    stream_store._number(at_ms)
    stream_store._number(minutes, 1, MAX_MINUTES)
    state = stream_store._load(conn, stream_id)
    if through is None:
        through = state["seq"]
    stream_store._number(through)
    check(through <= state["seq"], "Feature cursor beyond recorded stream", 409)
    lower = max(0, minute(at_ms) - (minutes-1)*MINUTE)
    latest = _current(conn, stream_id, state["batches"], state["checkpoint"])
    if checkpoint is not None:
        # An exact publication pin distinguishes two duplicate-only writes at
        # identical timestamps and sequences with different completion cursors.
        kind = proof.PREFIX + "cursor/" + stream_id
        saved = conn.execute("SELECT payload FROM desk_report WHERE id=? AND kind=?",
                             (stream_store._hex(checkpoint), kind)).fetchone()
        require(saved)
        end = proof.checked(checkpoint, kind, saved[0])["progress"]
        require(0 < end["batches"] <= state["batches"])
        if latest is not None:
            latest = _head(conn, stream_id, end["batches"])
            require(latest["checkpoint"] == checkpoint)
    if latest is None:
        return _legacy(conn, state, identity, at_ms, through, lower, checkpoint)
    head, partial = _cutoff(conn, stream_id, latest, at_ms, through)
    bars = _bars(conn, stream_id, identity, head, lower, minute(at_ms))
    gaps = list(_gaps(conn, stream_id, identity, head, lower))
    if partial:
        gaps.extend(_partial(conn, state, identity, head, partial, through, lower, bars))
    return dict(projection.result(through if partial else head["seq"], head["cursor"],
                                  head["marks"].get(identity), bars, gaps, at_ms, lower),
                generation=head["generation"], checkpoint=head["checkpoint"])
