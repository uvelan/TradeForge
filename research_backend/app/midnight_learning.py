"""Read-only historical research. No order path depends on outcome data."""
from typing import Literal

from fastapi import Query

from .db import transaction
from .midnight_market import stamp

JOIN = """ FROM midnight_observations o
           JOIN midnight_learning_runs r USING(run_id)
           JOIN midnight_outcomes y USING(run_id,case_id) """
QUALITY_JOIN = """ FROM (
  SELECT run_id,case_id,symbol,day,decision,pattern,side,
         symbol||'/'||decision||'/'||side AS event_key,
         json_extract(result,'$.state') AS state, json_extract(result,'$.net_r') AS net_r,
         json_extract(result,'$.reason') AS terminal_reason, NULL AS blocker,
         '/?midnight='||symbol||'/'||day||'/adaptive&policy=execution&case='||case_id||
            '&at='||decision||'&run='||run_id AS replay
  FROM midnight_quality_decisions
) o JOIN midnight_learning_runs r USING(run_id) """

STATS = """count(*) AS observations, count(distinct event_key) AS signals,
           count(*) FILTER (WHERE state='rejected') AS rejected,
           count(*) FILTER (WHERE state='unfilled') AS unfilled,
           count(net_r) AS closed, round(sum(net_r),4) AS net_r"""


def prior_summary(conn, run, day, case):
    # Match one pinned broker study. Exclude the current session and any late resolution.
    return dict(conn.execute("SELECT "+STATS+JOIN+"""
        WHERE run_id=? AND symbol=? AND pattern=? AND side=? AND day<? AND resolved_at<?
        AND state IN ('closed','rejected','unfilled','invalidated')""",
        (run, case["symbol"], case["pattern"], case["branch"], day.isoformat(), stamp(day))).fetchone())


def learning(workflow: Literal["reference","adaptive","execution"]="reference",
             symbol: Literal["AUDUSD","GBPUSD"] | None=None,
             feed: Literal["mt5:MetaQuotes-Demo","exness:standard","dukascopy:archived"] | None=None,
             state: Literal["rejected","unfilled","closed","invalidated","unresolved","filled"] | None=None,
             offset: int=Query(0,ge=0), limit: int=Query(20,ge=1,le=100)):
    execution = workflow=="execution"
    filters = {"workflow":"adaptive" if execution else workflow, "symbol":symbol, "feed":feed, "state":state}
    values = {k:v for k,v in filters.items() if v is not None}
    source = (QUALITY_JOIN if execution else JOIN)+" WHERE "+" AND ".join(k+"=:"+k for k in values)
    with transaction() as conn:
        conn.execute("BEGIN")
        summary = dict(conn.execute("SELECT "+STATS+source,values).fetchone())
        brokers = conn.execute("SELECT feed,"+STATS+source+" GROUP BY feed ORDER BY feed",values).fetchall()
        rows = conn.execute("""SELECT symbol,day,decision,side,pattern,feed,state,net_r,
                           coalesce(blocker,terminal_reason) AS reason,replay """+source+"""
                           ORDER BY decision DESC, feed, run_id, case_id LIMIT :limit OFFSET :offset""",
                           dict(values,limit=limit,offset=offset)).fetchall()
        if execution:
            summary["windows"] = conn.execute("""SELECT count(*) FROM midnight_quality_windows
                JOIN midnight_learning_runs USING(run_id)
                WHERE (:feed IS NULL OR feed=:feed) AND (:symbol IS NULL OR symbol=:symbol)""",
                dict(feed=feed,symbol=symbol)).fetchone()[0]
    return dict(summary=summary,brokers=[dict(b) for b in brokers],rows=[dict(r) for r in rows])
