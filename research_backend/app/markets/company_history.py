"""Dated company evidence. Append-only research receipts, never holdings or order authority."""
from datetime import datetime
import json
import sqlite3

from fastapi import APIRouter, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import TypeAdapter

from .. import db
from . import instrument_registry, providers
from .company_evidence import Batch, Day, Digest, Issuer, Key, Record, public_reference
from .contracts import IST, canonical, check, digest, timestamp

KIND = "COMPANY_HISTORY_V1/"
LINK = "COMPANY_LINK_V1/"
LIMIT = 512
VERSION = TypeAdapter(Record)
RESEARCH = dict(evidence="LOCAL_RESEARCH", order_authority=False)
EMPTY = "0" * 64


class HistoryRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def validated(request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(422, "Check issuer, dated evidence, source links and import permission.") from None

        return validated


router = APIRouter(prefix="/company-history", route_class=HistoryRoute)


def _load(conn, issuer, cutoff=None, cursor=None):
    # Keep the kind predicate indexable in both engines. The migrated sequence
    # orders separate corrections accepted within the same millisecond.
    seq = "rowid" if isinstance(conn, sqlite3.Connection) else "_tf_rowid"
    kind = KIND + issuer
    sql = "SELECT id,created,payload FROM desk_report WHERE kind=?"
    args = [kind]
    if cutoff is not None:
        sql += " AND created<=?"
        args.append(cutoff)
    rows = conn.execute(sql + f" ORDER BY created,{seq} LIMIT ?", (*args, LIMIT + 1)).fetchall()
    check(len(rows) <= LIMIT, "Issuer history exceeds the supported size", 409)
    versions, heads = [], {}
    sealed = True
    for key, created, payload in rows:
        try:
            body = json.loads(payload)
            sealed = body["batch_end"]
            if (type(sealed) is not bool or digest([kind, body]) != key or body["received_ms"] != created
                    or body["issuer_id"] != issuer or body["permitted"] is not True):
                raise ValueError
            item = VERSION.validate_python(body["record"]).model_dump()
            if timestamp(item["published"]) > created or item["replaces"] != heads.get(item["key"]):
                raise ValueError
        except (ValueError, TypeError, KeyError, HTTPException):
            raise HTTPException(409, "Company evidence failed integrity checks") from None
        heads[item["key"]] = key
        versions.append(dict(item, id=key, received_ms=created))
        if key == cursor:
            break
    check(sealed, "History cursor must end a complete import", 409)
    check(cursor is None or versions and cursor == versions[-1]["id"],
          "History cursor does not match this issuer and cutoff", 409)
    return versions


def _heads(versions):
    return {v["key"]: v for v in versions}


def _identity(row):
    # Corrections cannot silently turn one filing, security or event into another.
    fields = {
        "LISTING": ("venue", "symbol", "isin"),
        "MEMBERSHIP": ("venue", "isin", "index"),
        "SUSPENSION": ("venue", "isin"),
        "SECTOR": (),
        "FILING": ("period", "frequency", "scope"),
        "ACTION": ("isin", "action"),
    }
    return (row["kind"], *(row[k] for k in fields[row["kind"]]))


def _end(row):
    return row["end"] or "9999-12-31"


def _check_intervals(groups, key, row):
    prior = groups.get(key)
    check(not prior or prior <= row["start"], "Conflicting dated company evidence", 409)
    groups[key] = _end(row)


def _validate(rows):
    listings = [r for r in rows if r["kind"] == "LISTING"]
    check(listings, "Provide dated listing evidence for this issuer", 409)
    groups, unique = {}, set()
    for row in sorted(rows, key=lambda r: r.get("start", "")):
        kind = row["kind"]
        if kind == "LISTING":
            for field in ("symbol", "isin"):
                _check_intervals(groups, (field, row["venue"], row[field]), row)
        elif kind == "SECTOR":
            _check_intervals(groups, (kind,), row)
        elif kind in ("MEMBERSHIP", "SUSPENSION"):
            index = " ".join(row.get("index", "").upper().split())
            _check_intervals(groups, (kind, row["venue"], row["isin"], index), row)
            covered = row["start"]
            for listing in sorted(listings, key=lambda v: v["start"]):
                if (listing["venue"] == row["venue"] and listing["isin"] == row["isin"]
                        and listing["start"] <= covered < _end(listing)):
                    covered = _end(listing)
            check(covered >= _end(row), f"{kind.title()} lacks continuous dated listing evidence", 409)
        elif kind in ("FILING", "ACTION"):
            identity = _identity(row)
            if kind == "ACTION":
                linked = [v for v in listings if v["isin"] == row["isin"]]
                if row["action"] == "MERGER":
                    check(any(v["end"] == row["ex_date"] for v in linked)
                          and all(_end(v) < row["ex_date"] or
                                  v["end"] == row["ex_date"] and v["end_reason"] == "MERGER"
                                  for v in linked), "Merger requires matching terminal listing dates", 409)
                else:
                    identity += (row["ex_date"],)
                    check(any(item["start"] <= row["ex_date"] < _end(item) for item in linked),
                          "Action has no matching dated security", 409)
            check(identity not in unique, "Revise the existing filing or action instead", 409)
            unique.add(identity)


def _claim(conn, issuer, item, received, others):
    """Index issuer links without copying, overwriting or scanning other report types."""
    if item.listings_id:
        listings = instrument_registry._listings(conn, item.listings_id, datetime.fromisoformat(item.start).date())
        link = listings.get((item.venue, item.symbol))
        check(link and public_reference(link.source) and link.isin == item.isin and
              (link.end is None or item.end and item.end <= link.end.isoformat()),
              "Dated register does not cover this listing", 409)
        stamp = conn.execute("SELECT created FROM desk_report WHERE id=?", (item.listings_id,)).fetchone()[0]
        check(stamp <= received, "Dated listing evidence is not yet available", 409)

    for kind in (LINK + "isin/" + item.isin, LINK + item.venue + "/" + item.symbol):
        refs = conn.execute("SELECT id,payload FROM desk_report WHERE kind=? LIMIT ?", (kind, LIMIT + 1)).fetchall()
        check(len(refs) <= LIMIT, "Listing ownership needs review", 409)
        for link_id, payload in refs:
            try:
                body = json.loads(payload)
                if digest([kind, body]) != link_id:
                    raise ValueError
                owner = body["issuer_id"]
            except (ValueError, KeyError, TypeError):
                raise HTTPException(409, "Listing ownership failed integrity checks") from None
            if owner == issuer:
                continue
            check(not kind.startswith(LINK + "isin/"), "Security already belongs to a different issuer", 409)
            if owner not in others:
                other = _load(conn, owner)
                check(other and other[-1]["received_ms"] <= received, "Check other issuer history and clock", 409)
                others[owner] = _heads(other).values()
            check(not any(r["kind"] == "LISTING" and r["venue"] == item.venue and r["symbol"] == item.symbol
                          and r["start"] < (item.end or "9999-12-31") and item.start < _end(r)
                          for r in others[owner]), "Ticker already assigned on these dates", 409)
        body = {"issuer_id": issuer}
        conn.execute("INSERT OR IGNORE INTO desk_report VALUES(?,?,?,?)",
                     (digest([kind, body]), kind, received, canonical(body)))


@router.post("/import")
def import_records(req: Batch):
    issuer = req.issuer_id
    kind = KIND + issuer
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        received = providers.now()
        versions = _load(conn, issuer)
        check(not versions or versions[-1]["received_ms"] <= received, "Receipt clock moved backwards", 409)
        current = _heads(versions)
        writes, ids, others = [], [], {}
        for item in req.records:
            record = item.model_dump()
            prior = current.get(item.key)
            published = timestamp(item.published)
            check(published <= received, "Publication is in the future")
            if prior and all(prior.get(k) == v for k, v in record.items()):
                ids.append(prior["id"])
                continue
            check(item.replaces == (prior["id"] if prior else None),
                  "Stale or missing predecessor. Review the latest version", 409)
            if prior:
                check(_identity(record) == _identity(prior) and published >= timestamp(prior["published"]),
                      "A revision cannot change identity or predate its predecessor", 409)
            if item.kind == "LISTING":
                _claim(conn, issuer, item, received, others)
            writes.append((len(ids), record))
            current[item.key] = record
            ids.append(None)
        check(len(versions) + len(writes) <= LIMIT, "Issuer history limit reached", 409)
        _validate(list(current.values()))
        for i, (position, record) in enumerate(writes):
            body = dict(issuer_id=issuer, received_ms=received, permitted=True, record=record,
                        batch_end=i == len(writes) - 1, **RESEARCH)
            key = digest([kind, body])
            conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (key, kind, received, canonical(body)))
            from ..event_transitions import company
            company(conn,key,record,received)
            ids[position] = key
    return dict(issuer_id=issuer, received_ms=received, ids=ids, added=len(writes), **RESEARCH)


def _view(issuer, day, at, cursor):
    now = providers.now()
    cutoff = now if at is None else at
    check(0 <= cutoff <= now, "Use a past or current cutoff")
    today = datetime.fromtimestamp(cutoff // 1000, IST).date().isoformat()
    try:
        if day is not None:
            datetime.fromisoformat(day)
    except ValueError:
        raise HTTPException(422, "Invalid effective day") from None
    check(day is None or day <= today, "Day is after the cutoff in India")
    # The inclusive millisecond alone cannot identify a snapshot when imports
    # tie or an earlier-started transaction commits after the original read.
    with db.transaction() as conn:
        conn.execute("BEGIN")
        versions = [] if cursor == EMPTY else _load(conn, issuer, cutoff, cursor)
    return cutoff, day or today, versions


def _project(row, day):
    if row["kind"] == "ACTION":
        active = row["ex_date"] <= day
    elif row["kind"] == "FILING":
        active = row["period"] <= day
    else:
        active = row["start"] <= day < _end(row)
    return dict(row, active=active)


@router.get("")
def history(issuer_id: Issuer, day: Day | None = None, at_ms: int | None = None, cursor: Digest | None = None):
    cutoff, day, versions = _view(issuer_id, day, at_ms, cursor)
    records = [_project(row, day) for row in _heads(versions).values()]
    active = {row["kind"] for row in records if row["active"]}
    gaps = [] if records else ["UNKNOWN_ISSUER"]
    for kind, code in (("LISTING", "NO_ACTIVE_LISTING"), ("SECTOR", "MISSING_SECTOR"),
                       ("MEMBERSHIP", "MISSING_MEMBERSHIP"), ("FILING", "MISSING_FILING")):
        if kind not in active:
            gaps.append(code)
    actions = [r for r in records if r["kind"] == "ACTION"]
    if any(not r["record_date"] for r in actions):
        gaps.append("MISSING_RECORD_DATE")
    if any(r["action"] == "DIVIDEND" and not r["payment_date"] for r in actions):
        gaps.append("MISSING_PAYMENT_DATE")
    return dict(issuer_id=issuer_id, day=day, at_ms=cutoff, cursor=versions[-1]["id"] if versions else EMPTY,
                records=records, gaps=gaps, **RESEARCH)


@router.get("/revisions")
def revisions(issuer_id: Issuer, key: Key, at_ms: int | None = None, cursor: Digest | None = None):
    cutoff, day, versions = _view(issuer_id, None, at_ms, cursor)
    chain = [row for row in versions if row["key"] == key]
    check(chain, "No such evidence at this cutoff", 404)
    records = [dict(row, active=False) for row in chain[:-1]] + [_project(chain[-1], day)]
    return dict(issuer_id=issuer_id, key=key, at_ms=cutoff, cursor=versions[-1]["id"], records=records, **RESEARCH)
