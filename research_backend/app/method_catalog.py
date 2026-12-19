"""Versioned reference library. Read only the packaged public inventory, never a user profile."""
from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Literal

from fastapi import APIRouter, Query

from . import db, event_store, method_notes, practice, curriculum, curriculum_routes
from .markets.contracts import canonical, check, digest
from .markets.instrument_registry import Key, RegistryRoute
from .method_lessons import LESSONS

router = APIRouter(prefix="/methods", route_class=RegistryRoute)
router.include_router(method_notes.router)
router.include_router(practice.router)
router.include_router(curriculum_routes.router)
VERSION = "LEARNER_V1/version"
INDEX = Path(__file__).with_name("method_index.jsonl")
SUMMARY = ("id","title","market","revision","status","family","aliases","version","summary","source")


def _words(value):
    return " ".join(re.findall(r"[^\W_]+",str(value).casefold()))


@lru_cache(maxsize=1)
def _sources():
    with INDEX.open(encoding="utf-8") as stream:
        return json.loads(next(stream))["sources"]


@lru_cache(maxsize=1)
def _inventory():
    with INDEX.open(encoding="utf-8") as stream:
        header = json.loads(next(stream))
        check(header["version"]==1,"Unsupported reference index",409)
        items = {}
        for raw in stream:
            item = json.loads(raw)
            key = item["id"]
            check(key not in items and not key.startswith("saved."),"Invalid public method index",409)
            item["source_digest"] = header["sources"][item["source"]]
            items[key] = item
    return items


def _make(key, record):
    check(key in LESSONS or record,"Unknown method",404)
    guide = curriculum.guide(key,record)
    glossary = record.get("glossary",{})
    data = dict(id=key, family=key.partition(".")[0], title=record.get("label",key),
                source=record.get("source"),market=record.get("market"),settings=record.get("settings",{}),
                inventory_digest=record.get("digest"),source_digest=record.get("source_digest"),
                version=record.get("version"), practice=record.get("practice"),
                examples=record.get("examples",[]),aliases=glossary.get("aliases",[]),
                summary=glossary.get("meaning"),status="REFERENCE",horizon=None,difficulty=None,
                prerequisites=[],timeframe=None)
    if guide:
        data.update(guide,status="LESSON")
        data["aliases"] = sorted(set(data["aliases"]+glossary.get("aliases",[])))
        if record and record["source"] != data["source"]:
            data["inventory_source"] = record["source"]
            data["inventory_source_digest"] = data["source_digest"]
        try:
            data["source_digest"] = _sources()[data["source"]]
            if key.startswith("indicator."):
                data["playback_digest"] = _sources()["research_backend/app/indicator_demo.py"]
        except (OSError,ValueError,KeyError,TypeError,RecursionError,StopIteration):
            # A missing reference index cannot block a protective paper exit.
            data["source_digest"] = None
    data["revision"] = digest([VERSION,data])
    return data


@lru_cache(maxsize=4096)
def _current(key):
    # Event lessons have explicit identities and no JSX metadata dependency.
    return _make(key, {} if key.endswith(".v1") and key in LESSONS else _inventory().get(key,{}))


def pin(conn, method_id, stamp):
    if method_id not in LESSONS:
        return
    try:
        lesson_data = _current(method_id)
    except (OSError,ValueError,KeyError,TypeError,RecursionError,StopIteration):
        lesson_data = _make(method_id,{})
    ref = digest([VERSION,lesson_data])
    conn.execute("INSERT OR IGNORE INTO desk_report VALUES(?,?,?,?)",
                 (ref,VERSION,stamp,canonical(lesson_data)))
    return ref


def _read(conn, sql, args, kind):
    row = conn.execute(sql,args).fetchone()
    if not row:
        return None
    try:
        body = json.loads(row[1])
        check(isinstance(body,dict),"Invalid lesson evidence",409)
    except (ValueError,TypeError,RecursionError):
        check(False,"Invalid lesson evidence",409)
    check(digest([kind,body])==row[0],"Lesson reference failed integrity checks",409)
    return body


def lesson(method_id, *, conn=None, event_key=None):
    if not event_key:
        return _current(method_id)
    if conn is None:
        with db.transaction() as read:
            read.execute("BEGIN")
            return lesson(method_id,conn=read,event_key=event_key)
    kind = event_store.PREFIX+"key/"+event_key
    link = _read(conn,"SELECT id,payload FROM desk_report WHERE kind=?",(kind,),kind)
    check(link,"Unknown activity",404)
    envelope = event_store._read(conn,link["seq"])
    item = envelope["event"]
    check(item["key"]==event_key and item.get("lesson")==method_id,"Activity belongs to another method",409)
    ref = envelope.get("lesson_ref")
    if not ref:
        # Pre-library events identify the explicit v1 lesson but have no snapshot.
        data = dict(_current(method_id),legacy_reference=True)
        data.pop("revision")
        return dict(data,revision=digest([VERSION,data]))
    data = _read(conn,"SELECT id,payload FROM desk_report WHERE id=? AND kind=?",
                 (ref,VERSION),VERSION)
    check(data and data["id"]==method_id,"Saved lesson unavailable",409)
    return data


@lru_cache(maxsize=1)
def _searchable():
    entries = []
    for key in sorted(_inventory().keys() | LESSONS.keys()):
        m = _current(key)
        names = [_words(n) for n in [key,m["title"],*m["aliases"]]]
        terms = " ".join(names+[_words(m.get(field) or "") for field in
            ("family","version","market","horizon","difficulty","timeframe","source","status",
             "summary","rule","prerequisites","settings")])
        entries.append(({k:m.get(k) for k in SUMMARY},names,terms))
    return entries


@router.get("")
def search(q: str = "", market: Literal["All","FX","India"] = "All",
           kind: Literal["All","LESSON","REFERENCE"] = "All",
           offset: int = Query(0,ge=0,le=100000), limit: int = Query(20,ge=1,le=100)):
    check(len(q)<=160,"Use a shorter search phrase")
    wanted = _words(q)
    tokens = wanted.split()
    choices = []
    entries = _searchable()
    for m,names,terms in entries:
        if market!="All" and m["market"] not in (market,"FX and India","Connected markets"):
            continue
        if kind!="All" and m["status"]!=kind:
            continue
        if (tokens or not q.strip()) and all(t in terms for t in tokens):
            order = (wanted not in names, m["status"]!="LESSON", wanted not in names[1], m["title"].lower(),m["id"])
            choices.append((order,m))
    choices.sort(key=lambda row:row[0])
    taught = sum(m["status"]=="LESSON" for m,_,_ in entries)
    return dict(items=[m for _,m in choices[offset:offset+limit]],total=len(choices),offset=offset,
                coverage=dict(indexed=len(entries),lessons=taught,references=len(entries)-taught))


@router.get("/lesson")
def detail(id: str, event_key: Key | None = None):
    return lesson(id,event_key=event_key)
