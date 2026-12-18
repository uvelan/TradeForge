"""Content-addressed stream blocks and occurrence evidence on the existing research store."""
import json
import sqlite3

from .contracts import canonical, check, digest

PREFIX = "STREAM_V1/"
PROGRESS = ("stream_id", "source_id", "cursor", "seq", "segments", "segment_start_ms",
            "segment_rows", "last_received_ms", "gaps", "revisions", "duplicates",
            "watermarks", "last_ordinals", "head", "batches", "max_rows", "segment_ms")


def require(ok):
    check(ok, "Inconsistent stream evidence", 409)


def unpack(raw):
    try:
        result = json.loads(raw)
        require(isinstance(result, dict))
        return result
    except (TypeError, ValueError):
        require(False)


def progress(state):
    return {k: state[k] for k in PROGRESS}


def sequence(conn):
    # Avoid a whole-table PostgreSQL projection for SQLite's rowid.
    return "rowid" if isinstance(conn, sqlite3.Connection) else "_tf_rowid"


def insert(conn, kind, stamp, payload):
    pin = digest([kind, payload])
    conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (pin, kind, stamp, canonical(payload)))
    return pin


def checked(pin, kind, raw):
    body = unpack(raw)
    require(digest([kind, body]) == pin)
    return body


def last_checkpoint(conn, stream):
    kind = PREFIX + "cursor/" + stream
    row = conn.execute(f"SELECT id,payload FROM desk_report WHERE kind=? ORDER BY created DESC,{sequence(conn)} DESC LIMIT 1",
                       (kind,)).fetchone()
    if row:
        return row[0], checked(row[0], kind, row[1])
    return None, None


def occurrence(stream, row):
    """A gap is never a correction of a quote, even at the same source clock."""
    key = [stream, row["identity"], row["observed_ms"], row["ordinal"]]
    if row["kind"] == "GAP":
        key.extend((row["reason"], row.get("start_ms"), row.get("end_ms")))
    return PREFIX + "point/" + digest(key)


def value_hash(row):
    # Retrieval time can change on overlap. Keep the receipt from the original arrival.
    data = {k: v for k, v in row.items()
            if k not in ("seq", "late", "received_ms", "previous_seq", "source_id")}
    if data["kind"] == "REVISION":
        data["kind"] = "QUOTE"
    return digest(data)


def point(row):
    return dict(seq=row["seq"], fingerprint=value_hash(row))


def batches(items):
    items = list(items)
    for i in range(0, len(items), 250):
        yield items[i:i+250]


def reports(conn, kinds):
    """Page on the insertion sequence. PostgreSQL's regular cursor buffers a query."""
    seq = sequence(conn)
    marks = ",".join("?" for _ in kinds)
    lower = 0
    while True:
        batch = conn.execute(f"""SELECT {seq} AS record_no,id,kind,created,payload
            FROM desk_report WHERE kind IN ({marks}) AND {seq}>? ORDER BY {seq} LIMIT 512""",
            (*kinds, lower)).fetchall()
        for row in batch:
            lower = row[0]
            yield row
        if len(batch) < 512:
            return


def latest(conn, keys, *, before=None):
    """Lookup only the affected source occurrences, never project the entire archive."""
    result = {}
    for batch in batches(set(keys)):
        for _, pin, kind, _, raw in reports(conn, batch):
            item = checked(pin, kind, raw)
            if before is not None and item["seq"] >= before:
                continue
            if kind not in result or item["seq"] > result[kind]["seq"]:
                result[kind] = item
    return result


def index_points(conn, stream, stamp, rows):
    def records():
        for row in rows:
            kind = occurrence(stream, row)
            data = point(row)
            yield digest([kind, data]), kind, stamp, canonical(data)
    conn.executemany("INSERT INTO desk_report VALUES(?,?,?,?)", records())


def verify_points(conn, stream, rows):
    expected = {}
    for row in rows:
        kind = occurrence(stream, row)
        data = point(row)
        expected[digest([kind, data])] = (kind, canonical(data))
    for batch in batches(expected):
        marks = ",".join("?" for _ in batch)
        for pin, kind, raw in conn.execute(
                f"SELECT id,kind,payload FROM desk_report WHERE id IN ({marks})", batch):
            require(expected.pop(pin, None) == (kind, raw))
    require(not expected)


def block_key(stream, first):
    return PREFIX + f"offset/{stream}/{first:020d}"


def write_block(conn, state, stamp, block):
    stream = state["stream_id"]
    pin = insert(conn, PREFIX + "block/" + stream, stamp, block)
    conn.execute("INSERT INTO desk_policy VALUES(?,?)", (block_key(stream, block["first_seq"]), pin))
    state["head"] = pin


def _block(conn, stream, pin):
    kind = PREFIX + "block/" + stream
    row = conn.execute("SELECT payload FROM desk_report WHERE id=? AND kind=?", (pin, kind)).fetchone()
    require(row)
    return checked(pin, kind, row[0])


def _offsets(conn, lower, upper):
    comparison = ">="
    while True:
        batch = conn.execute(f"""SELECT key,payload FROM desk_policy
            WHERE key{comparison}? AND key<=? ORDER BY key LIMIT 128""", (lower, upper)).fetchall()
        for row in batch:
            yield row
        if len(batch) < 128:
            return
        comparison, lower = ">", batch[-1][0]


def blocks(conn, state, after=0, limit=None):
    """Seek via a sparse sequence index. Each block is immutable and predecessor-linked."""
    stream = state["stream_id"]
    if after == state["seq"]:
        return
    lower = block_key(stream, 1)
    stop = state["seq"] if limit is None else min(state["seq"], after+limit)
    upper = block_key(stream, stop)
    start = conn.execute("""SELECT key,payload FROM desk_policy
        WHERE key BETWEEN ? AND ? ORDER BY key DESC LIMIT 2""",
        (lower, block_key(stream, after+1))).fetchall()
    require(start)
    previous = start[1][1] if len(start) == 2 else None
    expected = None
    for offset, pin in _offsets(conn, start[0][0], upper):
        block = _block(conn, stream, pin)
        rows, first = block["rows"], block["first_seq"]
        require(offset == block_key(stream, first) and block["previous"] == previous)
        require((first == 1) == (previous is None))
        require(first == expected if expected is not None else first <= after+1 < first + len(rows))
        require(0 < len(rows) <= state["max_rows"] and block["last_seq"] == first + len(rows) - 1)
        require(block["last_seq"] <= state["seq"])
        require(all(r["seq"] == first+i for i, r in enumerate(rows)))
        verify_points(conn, stream, rows)
        expected, previous = first + len(rows), pin
        if expected == state["seq"] + 1:
            require(pin == state["head"])
        yield pin, block
    require(expected is not None and expected > stop)
