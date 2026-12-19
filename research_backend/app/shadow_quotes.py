"""Read a bounded, receipt-anchored stream suffix in the caller's snapshot.

Stream sequence spans multiple instruments. Validate every publication and
block through the inclusive review cutoff before filtering by identity. A
legacy capture without content-addressed feature heads cannot establish publication time.
Generation boundaries are the first immutable publication in a new generation,
including a duplicate-only checkpoint. A lease without a publication provides
no quote evidence. Its mutable heartbeat cannot change a past outcome.
"""
from fastapi import HTTPException

from .markets import feature_cache, feature_projection, stream_integrity as proof, stream_store

LIMIT = 8192
PAGE = 64


def _check(ok):
    if not ok:
        raise ValueError("Shadow quote evidence unavailable")


def _head_matches(head, key, stamp, cursor):
    point = cursor["progress"]
    _check(head["checkpoint"] == key and head["stamp"] == stamp
           and head["source"] == point["source_id"] and head["generation"] == cursor["generation"]
           and head["batch"] == point["batches"] and head["seq"] == point["seq"]
           and head["cursor"] == point["cursor"])


def _anchor(conn, state, pin, identity, cutoff):
    stream = state["stream_id"]
    kind = proof.PREFIX + "cursor/" + stream
    key = pin["checkpoint"]
    created, raw = conn.execute("SELECT created,payload FROM desk_report WHERE id=? AND kind=?",
                                (key,kind)).fetchone()
    cursor = proof.checked(key,kind,raw)
    point = cursor["progress"]
    _check(point["stream_id"] == stream and pin["source_id"] == point["source_id"] == state["source_id"]
           and pin["generation"] == cursor["generation"] <= state["generation"]
           and pin["cursor"] == point["cursor"] <= state["cursor"]
           and pin["seq"] == point["seq"] <= state["seq"]
           and pin["published_ms"] <= created <= cutoff
           and 0 < point["batches"] <= state["batches"])
    head = feature_cache._head(conn,stream,point["batches"])
    _head_matches(head,key,created,cursor)
    mark = head["marks"][identity]
    _check(mark["observed_ms"] <= pin["cursor"] <= cutoff
           and all(pin[k] == mark[k] for k in ("source_id","quote_seq","published_ms")))
    # The pinned quote may precede a peer's newer print or a duplicate-only
    # publication. Verify the original occurrence independently of the tail.
    (ref, block), = proof.blocks(conn,state,pin["quote_seq"]-1,1)
    quoted = block["rows"][pin["quote_seq"]-block["first_seq"]]
    _check(block["generation"] == pin["generation"] and quoted["identity"] == identity
           and quoted["kind"] == "QUOTE" and quoted["late"] is False
           and feature_projection.sample(quoted,pin["published_ms"]) == mark)
    _stamps(conn,stream,{ref:pin["published_ms"]})
    if block["last_seq"] != pin["seq"]:
        (ref, block), = proof.blocks(conn,state,pin["seq"]-1,1)
    _check(ref == point["head"] and block["last_seq"] == pin["seq"]
           and block["generation"] == pin["generation"])
    return point, created


def _stamps(conn, stream, stamps):
    kind = proof.PREFIX + "block/" + stream
    for keys in proof.batches(stamps):
        slots = ",".join("?" for _ in keys)
        found = conn.execute(f"SELECT id,created FROM desk_report WHERE kind=? AND id IN ({slots})",
                             (kind,*keys)).fetchall()
        _check(len(found) == len(keys) and all(stamps[k] == created for k,created in found))


def _heads(conn, state, point, cutoff):
    """Bound the index walk separately from the accepted market event count."""
    stream = state["stream_id"]
    first = n = point["batches"]+1
    upper = feature_cache._head_key(stream,state["batches"])
    while n <= state["batches"]:
        rows = conn.execute("""SELECT id,kind,created,payload FROM desk_report
            WHERE kind BETWEEN ? AND ? ORDER BY kind LIMIT ?""",
            (feature_cache._head_key(stream,n),upper,PAGE)).fetchall()
        _check(rows)
        page = []
        for key,kind,stamp,raw in rows:
            _check(kind == feature_cache._head_key(stream,n))
            head = proof.checked(key,kind,raw)
            _check(head["stamp"] == stamp)
            if stamp > cutoff:
                if page:
                    yield page
                return
            # Duplicate-only publications carry important generation/clock
            # evidence, but cannot permit an unbounded history replay.
            _check(n-first < 2*LIMIT and head["seq"]-point["seq"] <= LIMIT)
            page.append(head)
            n += 1
        yield page


def _publications(conn, state, pin, anchor, stamp, cutoff):
    stream = state["stream_id"]
    kind = proof.PREFIX + "cursor/" + stream
    prior, previous = anchor, pin["checkpoint"]
    packets = []
    for page in _heads(conn,state,anchor,cutoff):
        ids = [head["checkpoint"] for head in page]
        slots = ",".join("?" for _ in ids)
        rows = conn.execute(f"SELECT id,created,payload FROM desk_report WHERE kind=? AND id IN ({slots})",
                            (kind,*ids)).fetchall()
        indexed = {key:(created,proof.checked(key,kind,raw)) for key,created,raw in rows}
        for head in page:
            key = head["checkpoint"]
            created, cursor = indexed[key]
            _head_matches(head,key,created,cursor)
            point = cursor["progress"]
            _check(stamp <= created <= cutoff and point["stream_id"] == stream
                   and point["source_id"] == pin["source_id"] and cursor["generation"] == pin["generation"]
                   and cursor["previous"] == previous and point["batches"] == prior["batches"]+1
                   and cursor["start_cursor"] == prior["cursor"] <= point["cursor"]
                   and prior["seq"] <= point["seq"] <= state["seq"])
            if point["seq"] > prior["seq"]:
                packets.append((point,created,prior["cursor"]))
            else:
                _check(point["head"] == prior["head"])
            prior, previous, stamp = point, key, created
    if prior["batches"] == state["batches"]:
        _check(previous == state["checkpoint"])
    return packets


def _suffix(conn, state, pin, identity, anchor, packets):
    if not packets:
        return []
    count = packets[-1][0]["seq"] - pin["seq"]
    _check(0 < count <= LIMIT)
    prev, received = anchor["head"], anchor["last_received_ms"]
    result, stamps, index = [], {}, 0
    for key, block in proof.blocks(conn,state,pin["seq"],count):
        end, stamp, begin = packets[index]
        final = block["last_seq"] == end["seq"]
        _check(block["previous"] == prev and block["generation"] == pin["generation"]
               and block["start_cursor"] == begin and block["last_seq"] <= end["seq"]
               and block["end_cursor"] == (end["cursor"] if final else begin))
        prev = key
        stamps[key] = stamp
        for row in block["rows"]:
            _check(received <= row["received_ms"] <= stamp)
            received = row["received_ms"]
            _check(row.get("source_id") == pin["source_id"]
                   or row["kind"] == "GAP" and row.get("source_id") is None)
            if row["kind"] in ("QUOTE","REVISION"):
                _check(row["observed_ms"] <= end["cursor"])
            elif row.get("reason") == "NO_TICKS":
                _check(row.get("source_id") == pin["source_id"]
                       and begin <= row["start_ms"] < row["end_ms"] <= end["cursor"])
            if row["identity"] == identity:
                result.append(dict(row,published_ms=stamp))
        if final:
            _check(key == end["head"] and received == end["last_received_ms"])
            index += 1
    _check(index == len(packets))
    _stamps(conn,state["stream_id"],stamps)
    return result


def load(conn, pin, identity, deadline_ms, at_ms):
    """Return verified rows strictly after a paper pin, never a partial prefix."""
    try:
        _check(conn.in_transaction)
        stream_store._hex(identity)
        for field in ("stream_id", "checkpoint", "source_id"):
            stream_store._hex(pin[field])
        for field in ("seq", "quote_seq", "generation"):
            stream_store._number(pin[field],1)
        stream_store._number(pin["published_ms"])
        stream_store._number(pin["cursor"])
        _check(pin["quote_seq"] <= pin["seq"])
        cutoff = min(stream_store._number(at_ms),stream_store._number(deadline_ms))
        state = stream_store._load(conn,pin["stream_id"])
        anchor, stamp = _anchor(conn,state,pin,identity,cutoff)
        packets = _publications(conn,state,pin,anchor,stamp,cutoff)
        return _suffix(conn,state,pin,identity,anchor,packets)
    except (HTTPException, ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError, RecursionError):
        raise ValueError("Shadow quote evidence unavailable") from None
