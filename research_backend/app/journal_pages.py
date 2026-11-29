"""Read bounded journal pages and facets from one committed SQLite snapshot."""
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from .db import transaction
from .domain import JOURNAL_FIELDS, JOURNAL_TABLES, format_journal_entry

router = APIRouter(prefix="/api/journal")
Facet = Literal["instrument", "session", "setup", "kind", "category"]
FACETS = {"instrument": "instrument", "session": "session", "setup": "setup", "kind": "decision", "category": "kind"}
CHOICE_LIMIT = 50

# Only scalar metadata is selected. The image and full replay payload stay in SQLite.
PROJECTION = """WITH RECURSIVE evidence AS (SELECT """ + JOURNAL_FIELDS + """,
    coalesce(json_extract(plan.payload,'$.setup'),(SELECT substr(value,7) FROM json_each(context.payload,'$.tags')
        WHERE value GLOB 'setup-?*' ORDER BY key LIMIT 1)) AS setup,
    coalesce(json_extract(plan.payload,'$.session'),(SELECT upper(substr(value,9)) FROM json_each(context.payload,'$.tags')
        WHERE value GLOB 'session-?*' ORDER BY key LIMIT 1)) AS session,
    coalesce(json_extract(plan.payload,'$.symbol'),
        CASE json_extract(snap.metadata,'$.decision_replay.view')
          WHEN 'comparison' THEN json_extract(snap.metadata,'$.lanes[1].symbol')
          WHEN '2' THEN json_extract(replay.payload,'$.views."2".symbol')
          WHEN '3' THEN json_extract(replay.payload,'$.views."3".symbol')
          WHEN '4' THEN json_extract(replay.payload,'$.views."4".symbol')
          ELSE json_extract(snap.metadata,'$.symbol') END) AS instrument,
    json_extract(snap.metadata,'$.source') AS source, json_extract(snap.metadata,'$.cutoff') AS cutoff,
    json_type(snap.metadata,'$.decision_replay')='object' AS can_reopen,
    snap.id AS capture_id, plan.id AS plan_id,
    json_extract(context.payload,'$.supersedes') AS predecessor,
    json_extract(context.payload,'$.journal_origin') AS origin,
    EXISTS(SELECT 1 FROM json_each(context.payload,'$.tags') WHERE value='no-trade') AS tagged_pass
    """ + JOURNAL_TABLES + """
    LEFT JOIN plan_versions plan ON plan.trade_id=json_extract(context.payload,'$.plan_reference.trade_id')
        AND plan.version=json_extract(context.payload,'$.plan_reference.version')
    LEFT JOIN chart_snapshots snap ON snap.id=json_extract(context.payload,'$.snapshot_id')
    LEFT JOIN replay_sessions replay ON replay.id=json_extract(snap.metadata,'$.decision_replay.session_id')
        AND json_extract(snap.metadata,'$.decision_replay.view') IN ('2','3','4')
), roots AS (SELECT *, CASE
    WHEN plan_id IS NOT NULL AND NOT tagged_pass THEN 'Plan'
    WHEN capture_id IS NOT NULL AND json_extract(context,'$.plan_reference') IS NULL AND kind='CHART' AND (
        origin='CHART_PASS' OR (origin IS NULL AND tagged_pass AND title='No trade · '||instrument
        AND json_array_length(context,'$.tags')=1)
    ) THEN 'Pass' END AS decision FROM evidence WHERE predecessor IS NULL),
lineage(id,decision,capture_id,plan_id,kind,event_key,status) AS (
    SELECT id,decision,capture_id,plan_id,kind,event_key,status FROM roots WHERE decision IS NOT NULL
    UNION ALL
    SELECT child.id,parent.decision,parent.capture_id,parent.plan_id,parent.kind,parent.event_key,parent.status
    FROM lineage parent JOIN evidence child ON child.predecessor=parent.id
    WHERE child.capture_id IS parent.capture_id AND child.plan_id IS parent.plan_id
        AND child.kind=parent.kind AND child.event_key IS parent.event_key AND child.status IS parent.status
        AND (parent.decision!='Pass' OR json_extract(child.context,'$.plan_reference') IS NULL)
        AND (parent.decision!='Plan' OR NOT child.tagged_pass)
), classified AS (SELECT evidence.*,lineage.decision FROM evidence LEFT JOIN lineage ON lineage.id=evidence.id)
"""


def facet_page(db, field, after=None):
    column = FACETS[field]
    condition = "" if field == "category" else " AND decision IS NOT NULL"
    values = db.execute(PROJECTION + f"""SELECT DISTINCT {column} FROM classified WHERE {column} IS NOT NULL
        {condition} AND (? IS NULL OR {column}>?) ORDER BY {column} LIMIT ?""",
        (after, after, CHOICE_LIMIT + 1)).fetchall()
    items = [row[0] for row in values[:CHOICE_LIMIT]]
    return {"items": items, "next": items[-1] if len(values)>CHOICE_LIMIT else None}


@router.get("/choices")
def journal_choices(field: Facet, after: str = Query(max_length=10000)):
    with transaction() as db:
        return facet_page(db, field, after)


def page_rows(db, where, params, cursor, limit):
    boundary = ""
    if cursor is not None:
        try:
            decoded = json.loads(cursor)
            if not isinstance(decoded, list) or len(decoded) != 2 or not all(isinstance(v, str) for v in decoded):
                raise ValueError
            stamp, key = decoded
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, "Invalid journal page cursor") from exc
        boundary = " AND (created_at,id)<(?,?)"
        params = [*params, stamp, key]
    page = db.execute(PROJECTION + """SELECT id,sequence,title,kind,created_at,content,event_key,status,context,
        session,setup,instrument,source,cutoff,can_reopen,decision,
        id IN (SELECT json_extract(payload,'$.supersedes') FROM journal_entry_context
               WHERE json_extract(payload,'$.supersedes') IS NOT NULL) AS is_superseded
        FROM classified WHERE """ + where + boundary + " ORDER BY created_at DESC,id DESC LIMIT ?",
        [*params,limit+1]).fetchall()
    items = []
    for record in page[:limit]:
        row = dict(record)
        summary = {k:row.pop(k) for k in ("session","setup","instrument","source","cutoff")}
        decision, bookmark = row.pop("decision"), row.pop("can_reopen")
        if decision:
            row["decision_summary"] = {**summary, "kind":decision}
            if bookmark:
                row["decision_summary"]["can_reopen"] = True
        if not row["is_superseded"]:
            row.pop("is_superseded")
        items.append(format_journal_entry(row))
    next_cursor = json.dumps([items[-1]["created_at"], items[-1]["id"]]) if len(page)>limit else None
    return items, next_cursor


def journal_list():
    with transaction() as db:
        return page_rows(db, "1", [], None, 500)[0]


@router.get("/page")
def journal_page(instrument: str = Query("",max_length=64), session: str = Query("",max_length=64),
                 setup: str = Query("",max_length=10000), decision: Literal["","Plan","Pass"] = "",
                 category: str = Query("",max_length=16), q: str = Query("",max_length=256),
                 cursor: str | None = Query(None,max_length=256), limit: int = Query(50,ge=1,le=100)):
    conditions, params = ["1"], []
    for field, value in (("instrument",instrument),("session",session),("setup",setup),("decision",decision),("kind",category)):
        if value:
            conditions.append(f"{field}=?")
            if field not in ("kind","decision"):
                conditions.append("decision IS NOT NULL")
            params.append(value)
    if q.strip():
        conditions.append("""(instr(journal_casefold(id),?) OR instr(journal_casefold(title),?) OR instr(journal_casefold(content),?)
            OR EXISTS(SELECT 1 FROM json_each(context,'$.tags') WHERE instr(journal_casefold(value),?)))""")
        params.extend([q.strip().casefold()]*4)
    where = " AND ".join(conditions)
    with transaction() as db:
        if q.strip():
            db.create_function("journal_casefold", 1, str.casefold, deterministic=True)
        db.execute("BEGIN")
        total = db.execute("SELECT count(*) FROM journal_entries").fetchone()[0]
        matching = db.execute(PROJECTION+"SELECT count(*) FROM classified WHERE "+where,params).fetchone()[0]
        items, next_cursor = page_rows(db, where, params, cursor, limit)
        facets = {field:facet_page(db,field) for field in FACETS}
    return dict(items=items, total=total, matching=matching, next_cursor=next_cursor,
                choices={k:v["items"] for k,v in facets.items()}, choice_after={k:v["next"] for k,v in facets.items()})
