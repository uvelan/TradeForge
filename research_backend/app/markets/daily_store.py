"""Content-addressed market evidence. Revisions are append-only, including corrections."""
import json
from typing import Annotated

from pydantic import Field

from .. import db, domain
from ..schemas import JournalInput
from .contracts import Instrument, canonical, check, digest

Key = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]


def unpack(row):
    check(row, "Saved research item unavailable for this instrument", 404)
    body = json.loads(row["payload"])
    check(digest(body) == row["id"] and all(body[k] == row[k] for k in
          ("venue", "symbol", "kind", "name", "revision")), "Research record failed integrity check", 409)
    return dict(body, id=row["id"], created=row["created"], journal=row["journal"])


def get(inst: Instrument, kind, key):
    return unpack(db.one("SELECT * FROM daily_research WHERE id=? AND venue=? AND symbol=? AND kind=?",
                         (key, inst.venue, inst.symbol, kind)))


def latest(inst, kind, name):
    row = db.one("""SELECT * FROM daily_research WHERE venue=? AND symbol=? AND kind=? AND name=?
                  ORDER BY revision DESC LIMIT 1""", (inst.venue, inst.symbol, kind, name))
    return unpack(row) if row else None


def save(inst, kind, name, data, *, expected=None, note=None):
    scope = (inst.venue, inst.symbol, kind, name)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("""SELECT * FROM daily_research WHERE venue=? AND symbol=? AND kind=? AND name=?
                            ORDER BY revision DESC LIMIT 1""", scope).fetchone()
        previous = unpack(row) if row else None
        version = previous["revision"] if previous else 0
        if expected is not None:
            check(version == expected, "A newer revision exists. Reopen it before saving.", 409)
        if previous and previous["data"] == data:
            return previous
        body = dict(venue=inst.venue, symbol=inst.symbol, kind=kind, name=name, revision=version+1,
                    parent=previous["id"] if previous else None, data=data)
        key, now, journal = digest(body), db.utc_now(), None
        if note:
            entry = JournalInput(kind="R", title=f"{inst.venue} · {inst.symbol} · {kind.lower()} · v{version+1}",
                                 content=note, tags=[inst.venue.lower(), "research"])
            journal = domain.insert_journal(conn, entry)[0]
            conn.execute("INSERT INTO cash_journal_link VALUES (?,?,?)", (journal, inst.venue, inst.symbol))
        conn.execute("INSERT INTO daily_research VALUES (?,?,?,?,?,?,?,?,?)",
                     (key, *scope, version+1, now, canonical(body), journal))
    if note:
        domain.journal_materialize()
    return dict(body, id=key, created=now, journal=journal)


def catalog(inst, before=2**53-1):
    return db.rows("""SELECT rowid AS cursor,id,kind,name,revision,created,journal,
                    json_extract(payload,'$.data.summary') AS summary
                    FROM daily_research WHERE venue=? AND symbol=? AND rowid<?
                    ORDER BY rowid DESC LIMIT 100""", (inst.venue, inst.symbol, before))
