"""Private, append-only learner notes with exact lesson and optional timeline pins."""
from datetime import date
import json
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import Field, model_validator

from . import db, event_store
from .markets import providers
from .markets.contracts import Input, canonical, check, digest

PREFIX = "LEARNER_V1/"
NOTES = PREFIX + "note/"
MAX_SEQ = 2**53-1
Key = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Method = Annotated[str, Field(pattern=r"^[a-zA-Z0-9._:/-]{1,180}$")]
Context = Annotated[str, Field(pattern=r"^(GENERAL|[a-f0-9]{64})$")]
Tag = Annotated[str, Field(min_length=1, max_length=48)]


class Note(Input):
    method_id: Method
    method_revision: Key
    expected_id: Key | None = None
    text: str = Field(min_length=1, max_length=4000)
    tags: list[Tag] = Field(default_factory=list, max_length=12)
    next_review: str | None = Field(None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    event_key: Key | None = None

    @model_validator(mode="after")
    def validate_note(self):
        if self.next_review:
            date.fromisoformat(self.next_review)
        if any(not tag.isprintable() or "," in tag for tag in self.tags):
            raise ValueError("Use separate printable tags")
        if len({tag.casefold() for tag in self.tags}) != len(self.tags):
            raise ValueError("Duplicate mistake tag")
        if any(ord(c) < 32 and c not in "\n\r\t" for c in self.text):
            raise ValueError("Invalid control character")
        return self


class _PrivateRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def private(request):
            try:
                response = await handle(request)
            except RequestValidationError:
                raise HTTPException(422, "Check the lesson, note, tags and calendar date.") from None
            response.headers["Cache-Control"] = "no-store"
            return response

        return private


router = APIRouter(prefix="/notes", route_class=_PrivateRoute)


def _require(ok):
    check(ok, "Saved learning evidence is inconsistent", 409)


def _decode(key, kind, raw):
    try:
        body = json.loads(raw)
        _require(isinstance(body, dict) and digest([kind, body]) == key)
        return body
    except (TypeError, ValueError, RecursionError):
        _require(False)


def _one(conn, kind):
    rows = conn.execute("SELECT id,payload FROM desk_report WHERE kind=? LIMIT 2", (kind,)).fetchall()
    _require(len(rows) < 2)
    if rows:
        return rows[0][0], _decode(rows[0][0], kind, rows[0][1])


def _insert(conn, kind, stamp, body):
    key = digest([kind, body])
    conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (key, kind, stamp, canonical(body)))
    return key


def _index(method_id, context=None):
    if not method_id:
        return NOTES
    return PREFIX + "index/" + digest([method_id, context]) + "/"


def _page(conn, prefix, before, limit):
    """Padded publication numbers order same-clock writes independently of database row IDs."""
    lower, upper = prefix+"0000000000000001", prefix+f"{before-1:016d}"
    rows = conn.execute("""SELECT id,kind,payload FROM desk_report WHERE kind BETWEEN ? AND ?
                           ORDER BY kind DESC LIMIT ?""", (lower, upper, limit)).fetchall()
    return [(key, _decode(key, kind, raw)) for key, kind, raw in rows]


def _get(conn, key):
    row = conn.execute("SELECT kind,payload FROM desk_report WHERE id=?", (key,)).fetchone()
    check(row and row[0].startswith(NOTES), "Learning note unavailable", 404)
    return _decode(key, row[0], row[1])


def _summary(key, note):
    return dict(note["fields"], id=key)


def _context(note):
    fields = note["fields"]
    return _index(fields["method_id"], fields["event_key"] or "GENERAL")


def _snapshot_key(method_id, revision):
    return PREFIX + "lesson/" + digest([method_id, revision])


def _lesson(conn, note):
    fields = note["fields"]
    stored = _one(conn, _snapshot_key(fields["method_id"], fields["method_revision"]))
    _require(stored and stored[0] == note["lesson_pin"])
    return stored[1]


def _pin(conn, req, prior, stamp):
    if prior and prior["fields"]["method_revision"] == req.method_revision:
        return prior["lesson_pin"], _lesson(conn, prior)
    from . import method_catalog
    try:
        options = {"conn": conn, "event_key": req.event_key} if req.event_key else {}
        lesson = method_catalog.lesson(req.method_id, **options)
    except HTTPException as error:
        if error.status_code == 409:
            raise HTTPException(409, "Lesson evidence unavailable") from None
        raise HTTPException(404, "Lesson unavailable") from None
    except KeyError:
        raise HTTPException(404, "Lesson unavailable") from None
    check(lesson and lesson.get("id") == req.method_id, "Lesson unavailable", 404)
    check(lesson.get("revision") == req.method_revision, "Reload the changed lesson before saving", 409)
    kind = _snapshot_key(req.method_id, req.method_revision)
    stored = _one(conn, kind)
    if stored:
        _require(stored[0] == digest([kind, lesson]))
        return stored
    return _insert(conn, kind, stamp, lesson), lesson


def _event(conn, req):
    if not req.event_key:
        return None
    link = _one(conn, event_store.PREFIX+"key/"+req.event_key)
    check(link, "Linked event unavailable", 404)
    try:
        seq = link[1]["seq"]
        event = event_store._read(conn, seq)["event"]
        _require(event["seq"] == seq and event["key"] == req.event_key)
        check(event["lesson"] == req.method_id, "Choose an event for this lesson", 409)
        return event
    except (KeyError, ValueError, TypeError, RecursionError):
        _require(False)


def _detail(conn, key, note):
    return dict(_summary(key, note), lesson=_lesson(conn, note), event=note["event"])


@router.post("")
def save(req: Note):
    """Serialize compare-and-append. Retry the exact prior command even after later edits."""
    command = PREFIX + "write/" + digest(req.model_dump())
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        retry = _one(conn, command)
        if retry:
            key = retry[1]["note"]
            note = _get(conn, key)
            _require(note["command"] == command)
            return _detail(conn, key, note)
        chain = _index(req.method_id, req.event_key or "GENERAL")
        latest = _page(conn, chain, MAX_SEQ+1, 1)
        current = latest[0][1]["note"] if latest else None
        check(current == req.expected_id, "Reload the latest note for this lesson and event", 409)
        prior = _get(conn, current) if current else None
        _require(not prior or _context(prior) == chain)
        stamp = providers.now()
        event = _event(conn, req)
        pin, lesson = _pin(conn, req, prior, stamp)
        previous = _page(conn, NOTES, MAX_SEQ+1, 1)
        seq = previous[0][1]["seq"]+1 if previous else 1
        _require(seq <= MAX_SEQ)
        fields = dict(req.model_dump(exclude={"expected_id"}), previous_id=current, created_ms=stamp,
                      title=lesson["title"], market=lesson["market"],
                      version=prior["fields"]["version"]+1 if prior else 1)
        note = dict(seq=seq, fields=fields, event=event, lesson_pin=pin, command=command)
        suffix = f"{seq:016d}"
        key = _insert(conn, NOTES+suffix, stamp, note)
        for kind in (chain+suffix, _index(req.method_id)+suffix, command):
            _insert(conn, kind, stamp, dict(note=key))
        return dict(_summary(key, note), lesson=lesson, event=event)


@router.get("")
def history(method_id: Method | None = None, context: Context | None = None,
            before: Key | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 25):
    check(not context or method_id, "Choose a method before filtering by event")
    prefix = _index(method_id, context)
    with db.transaction() as conn:
        conn.execute("BEGIN")
        upper = MAX_SEQ+1
        if before:
            anchor = _get(conn, before)
            check((not method_id or anchor["fields"]["method_id"] == method_id)
                  and (not context or _context(anchor) == prefix), "Cursor outside this history", 409)
            upper = anchor["seq"]
        rows = _page(conn, prefix, upper, limit+1)
        if method_id and rows:
            ids = [link["note"] for _, link in rows[:limit]]
            marks = ",".join("?" for _ in ids)
            saved = {key: _decode(key, kind, raw) for key, kind, raw in conn.execute(
                f"SELECT id,kind,payload FROM desk_report WHERE id IN ({marks})", ids) if kind.startswith(NOTES)}
            _require(len(saved) == len(ids) and all(
                note["fields"]["method_id"] == method_id and (not context or _context(note) == prefix)
                for note in saved.values()))
            items = [_summary(key, saved[key]) for key in ids]
        else:
            items = [_summary(key, note) for key, note in rows[:limit]]
        return dict(items=items, next=items[-1]["id"] if len(rows) > limit else None)


@router.get("/{key}")
def reopen(key: Key):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return _detail(conn, key, _get(conn, key))
