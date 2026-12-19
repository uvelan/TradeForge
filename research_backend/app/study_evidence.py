"""Bounded tail reads for local research projections. Cursors refer to immutable input IDs."""
import json

from .markets.contracts import check, digest
from .markets.stream_integrity import sequence, insert

PREFIX = "STUDY_V1/"


def policy(conn,key):
    row = conn.execute("SELECT payload FROM desk_policy WHERE key=?",(key,)).fetchone()
    return row[0] if row else None


def point(conn,key,value):
    conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",(key,value))


def read(key,kind,raw):
    try:
        record = json.loads(raw)
        check(digest([kind,record])==key and record["order_authority"] is False,
              "Invalid research receipt",409)
        return record
    except (ValueError,TypeError,KeyError,RecursionError):
        check(False,"Research evidence unavailable",409)


def one(conn,kind,key):
    row = conn.execute("SELECT payload FROM desk_report WHERE id=? AND kind=?",(key,kind)).fetchone()
    check(row,"No matching research receipt",404)
    return read(key,kind,row[0])


def scan(conn,kind,*,anchor=None,reverse=False,limit=20):
    order = sequence(conn)
    args = [kind]
    condition = ""
    if anchor:
        value = conn.execute(f"SELECT {order} AS position_id,created FROM desk_report WHERE id=? AND kind=?",
                             (anchor,kind)).fetchone()
        check(value,"Research cursor does not match this history",409)
        op = "<" if reverse else ">"
        condition = f" AND created{op}=? AND (created{op}? OR {order}{op}?)"
        args.extend([value[1],value[1],value[0]])
    direction = "DESC" if reverse else "ASC"
    return conn.execute(f"SELECT id,payload FROM desk_report WHERE kind=?{condition} ORDER BY created {direction},{order} {direction} LIMIT ?",
                        (*args,limit)).fetchall()


def append(conn,kind,stamp,data):
    check(kind.startswith(PREFIX) and data["order_authority"] is False,"Only research receipts allowed",409)
    return insert(conn,kind,stamp,data)
