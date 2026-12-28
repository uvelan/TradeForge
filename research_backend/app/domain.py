"""Trade planning, audit trail, journal and AI export/import without LLM APIs."""
from __future__ import annotations
from datetime import datetime,timezone
from decimal import Decimal
import csv
import hashlib
import io
import json
import os
import re
import stat
import uuid
import zipfile
from pathlib import PureWindowsPath
from fastapi import HTTPException
from .schemas import SignalReference, TradePlan, Outcome, JournalInput, ReviewInput, ReviewV1
from .risk import evaluate
from .review_integrity import AMBIGUOUS, CLEAN, submission_history_available
from .smt_clock import historical_payload, transition_instant
from .db import transaction, rows, one, utc_now
from .config import EXPORT_DIR, JOURNAL_DIR, JOURNAL_FILE


def _id(prefix:str)->str: return prefix+'-'+uuid.uuid4().hex[:12].upper()

def _json(value)->str: return json.dumps(value,sort_keys=True,default=str,ensure_ascii=False)


def resolve_signal(db, reference: SignalReference | None, *, include_capture=False) -> dict | None:
    if reference is None:
        return None
    if reference.status == "SMT_SOURCE_CORRECTED":
        row = db.execute("SELECT payload FROM smt_source_corrections WHERE event_key=?",
                         (reference.event_key,)).fetchone()
    else:
        row = db.execute(f"SELECT {historical_payload('h')} AS payload FROM smt_event_history h WHERE event_key=? AND status=?",
                         (reference.event_key, reference.status)).fetchone()
    if row is None:
        raise HTTPException(422, "Linked signal revision unavailable")
    signal = json.loads(row["payload"])
    if not include_capture:
        signal.pop("capture", None)
    return signal


def _snapshot_matches_id(snapshot_id, metadata, png):
    return (isinstance(metadata, str) and isinstance(png, bytes)
            and hashlib.sha256(metadata.encode()+png).hexdigest()==snapshot_id)


def resolve_snapshot(db, snapshot_id:str|None):
    if snapshot_id is None:
        return None
    row=db.execute("SELECT metadata,png,created_at FROM chart_snapshots WHERE id=?",(snapshot_id,)).fetchone()
    if row is None:
        raise HTTPException(422,"Linked chart snapshot unavailable")
    if not _snapshot_matches_id(snapshot_id, row["metadata"], row["png"]):
        raise HTTPException(409,"Chart snapshot checksum mismatch")
    return json.loads(row["metadata"]),row["png"],row["created_at"]


def validate_saved_replay(session):
    from .chart_bar import archived_chart_bar
    from .indicator_coverage import closed_candle_receipt
    from .market import FRAME_MIN
    settings = session["request"]
    if settings.get("source") not in ("MT5_SAVED", "DUKASCOPY_SAVED") or settings.get("signal_reference"):
        return
    for pane in (session["market"], *session["views"].values()):
        for bar in pane.get("candles", []):
            try:
                archived_chart_bar(bar)
                if not settings.get("window_bars"):
                    closed_candle_receipt(bar, FRAME_MIN[pane["timeframe"]] * 60)
                    if not bar.get("closed", True):
                        raise ValueError("Saved replay contains an unclosed candle")
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc


def verified_decision_session(db, session_id):
    row = db.execute("SELECT payload FROM replay_sessions WHERE id=?", (session_id,)).fetchone()
    if row is None or hashlib.sha256(row["payload"].encode()).hexdigest() != session_id:
        raise HTTPException(409, "Decision replay unavailable or changed")
    session = json.loads(row["payload"])
    validate_saved_replay(session)
    return session


def archived_snapshot_lane(db, meta, lane):
    """Recover only the plotted native bars attested by the original partition pins."""
    from .chart_snapshot_lanes import reconstruct_lane
    bars = reconstruct_lane(db,lane,provider="MT5")
    return dict(lane,source="MT5_SAVED",candles=bars)


def quick_primary_selection(db, meta):
    """Recover a single-instrument quick chart only from its immutable session prefix."""
    session = verified_decision_session(db, meta["clock_replay_session_id"])
    market = session["market"]
    if market.get("replay_cutoffs") or "comparison" in session["views"]:
        return None
    from .chart_bar import ChartBar
    from .indicator_coverage import closed_candle_receipt, replay_availability
    from .market import FRAME_MIN
    bars = market["candles"]
    step = FRAME_MIN[market["timeframe"]] * 60
    try:
        receipts = [closed_candle_receipt(b, step) for b in bars]
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    positions = [i for i, t in enumerate(receipts) if t == meta.get("chart_cutoff_native")]
    if meta.get("lanes"):
        positions = [i for i in positions if i+1 == len(meta["lanes"][0]["bar_times"])]
    if len(positions) != 1:
        raise HTTPException(409, "Original quick chart selection cannot be established")
    prefix = bars[:positions[0]+1]
    plotted = [ChartBar(**b).model_dump() for b in prefix]
    lane = {key:market[key] for key in ("symbol","timeframe","feed_id","price_basis","partitions")}
    lane.update(role="primary", bar_times=[b["time"] for b in prefix], last_bar=plotted[-1],
                ohlc_sha256=hashlib.sha256(json.dumps(plotted,sort_keys=True,separators=(",",":")).encode()).hexdigest())
    if meta.get("lanes") and any(meta["lanes"][0].get(k) != v for k,v in lane.items()):
        raise HTTPException(409, "Primary chart differs from its original quick replay selection")
    pinned = archived_snapshot_lane(db, meta, lane)["candles"]
    if any(not b.get("closed",True) or replay_availability(b,step) != t for b,t in zip(pinned,receipts)):
        raise HTTPException(409, "Original quick chart receipt differs from pinned archive")
    return lane


def snapshot_clock_metadata(db, meta):
    # Projection is read-side. The original row, identifier and PNG remain immutable.
    if meta.get("source") == "DUKASCOPY_SAVED":
        from .chart_snapshot_lanes import reconstruct_lane
        for lane in meta.get("lanes", []):
            reconstruct_lane(db, lane, provider="DUKASCOPY", cutoff=meta.get("cutoff"))
    if meta.get("source") != "MT5_SAVED" or meta.get("cutoff") is None:
        return meta
    from .mt5_session_clock import live_session_candles, archived_availability
    from .market import FRAME_MIN
    lanes = meta.get("lanes", [])
    if meta.get("clock_replay_session_id") and not meta.get("decision_replay") and len(lanes) <= 1:
        primary = quick_primary_selection(db, meta)
        if primary:
            lanes = [primary]
    native = meta.get("chart_cutoff_native")
    if native is None and not lanes:
        raise HTTPException(409, "Original MT5 snapshot clock lacks pinned evidence")
    cutoff = meta["cutoff"] if native is not None else None
    projected_lanes = []
    for lane in lanes:
        pane = archived_snapshot_lane(db,meta,lane)
        step = FRAME_MIN[pane["timeframe"]]*60
        bars = live_session_candles(pane["candles"],pane["timeframe"],pane)["candles"]
        if any(b.get("session_utc_open") is None for b in bars):
            raise HTTPException(409, "Original MT5 snapshot lane clock is unverified")
        if cutoff is None:
            from .indicator_coverage import replay_availability
            bar = next((b for b in bars if replay_availability(b,step) == meta["cutoff"]),None)
            if bar is None:
                raise HTTPException(409, "Original MT5 snapshot cutoff is not established by its plotted bars")
            cutoff = archived_availability(bar,pane["timeframe"],pane)
            if cutoff is None:
                raise HTTPException(409, "Original MT5 snapshot availability clock is unverified")
        arrivals = [archived_availability(b,pane["timeframe"],pane) for b in bars]
        if any(t is None for t in arrivals):
            raise HTTPException(409, "Original MT5 snapshot availability clock is unverified")
        available = max(arrivals)
        if available > cutoff:
            raise HTTPException(409, "Original MT5 snapshot lane extends beyond the frozen cutoff")
        projected_lanes.append(dict(lane, latest_bar_available_at=available))
    projected = dict(meta,chart_cutoff_native=native if native is not None else meta["cutoff"],
                     cutoff=cutoff,cutoff_domain="UTC")
    if lanes:
        projected["lanes"] = projected_lanes
        if "chart_evidence_through" in meta:
            projected["chart_evidence_through"] = max(l["latest_bar_available_at"] for l in projected_lanes)
    return projected


def validate_snapshot_clock(db, meta):
    """Verify native coordinates using immutable server-side evidence, never a submitted UTC label."""
    native = meta.get("chart_cutoff_native")
    if native is None:
        if meta.get("clock_replay_session_id") and meta.get("cutoff") is not None:
            raise HTTPException(409, "Replay clock proof requires its native chart coordinate")
        return
    if meta.get("source") not in ("MT5","MT5_SAVED") or meta.get("cutoff") is None:
        raise HTTPException(409, "Broker chart requires a verified UTC cutoff")
    from .mt5_session_clock import live_session_candles
    from .market import FRAME_MIN
    reference = meta.get("signal_reference")
    if reference:
        event = resolve_signal(db, SignalReference(**reference), include_capture=True)
        from .smt_capture import verified_capture
        capture = verified_capture(event)
        origin = event["provenance"]["primary"]
        pane = dict(origin, timeframe=event["provenance"]["timeframe"], candles=capture["primary"]["bars"])
    else:
        session_id = meta.get("clock_replay_session_id")
        if not session_id:
            if meta.get("source") != "MT5_SAVED" or not meta.get("lanes"):
                raise HTTPException(409, "Frozen broker chart lacks a recorded clock reference")
            pane = archived_snapshot_lane(db, meta, meta["lanes"][0])
        else:
            session = verified_decision_session(db, session_id)
            pane = session["market"]
            from .mt5_session_clock import replay_position_utc
            if native in pane.get("replay_cutoffs", []):
                projected = replay_position_utc(pane,native)
                if projected is None or projected != meta["cutoff"]:
                    raise HTTPException(409, "Replay position and UTC cutoff disagree or have an unverified clock")
                if (pane.get("symbol"),pane.get("timeframe"),pane.get("source")) != (meta.get("symbol"),meta.get("timeframe"),meta.get("source")):
                    raise HTTPException(409, "Recorded clock context differs from chart")
                return
    if (pane.get("symbol"), pane.get("timeframe"), pane.get("source")) != (
            meta.get("symbol"), meta.get("timeframe"), meta.get("source")):
        raise HTTPException(409, "Recorded clock context differs from chart")
    step = FRAME_MIN[pane["timeframe"]]*60
    native_bars = [{k: v for k, v in b.items() if k != "session_utc_open"} for b in pane["candles"]]
    bars = live_session_candles(native_bars, pane["timeframe"], pane)["candles"]
    from .indicator_coverage import replay_availability
    from .mt5_session_clock import archived_availability
    bar = next((b for b in bars if replay_availability(b,step) == native), None)
    if bar is None or archived_availability(bar,pane["timeframe"],pane) != meta["cutoff"]:
        raise HTTPException(409, "Broker chart coordinate and UTC cutoff disagree or have an unverified clock")


def validate_plan_snapshot(db,plan:TradePlan):
    capture=resolve_snapshot(db,plan.snapshot_id)
    if capture and capture[0].get("lanes"):
        snapshot_clock_metadata(db, capture[0])
    if capture is not None and (capture[0]["symbol"]!=plan.symbol or capture[0]["timeframe"]!=plan.timeframe):
        # A captured comparison or numbered pane can be the instrument being planned.
        bookmark = capture[0].get("decision_replay")
        pane = {}
        if bookmark and bookmark["view"] != "primary":
            session = verified_decision_session(db, bookmark["session_id"])
            pane = session["views"].get(bookmark["view"], {})
        if (pane.get("symbol"), pane.get("timeframe")) != (plan.symbol, plan.timeframe):
            raise HTTPException(422,"Snapshot symbol or timeframe differs from plan")
    return capture


def linked_signal(db, plan: TradePlan) -> dict | None:
    signal = resolve_signal(db, plan.signal_reference)
    if signal is None:
        return None
    provenance = signal["provenance"]
    if plan.symbol not in {provenance[side]["symbol"] for side in ("primary", "comparison")} or plan.timeframe != provenance["timeframe"]:
        # A London M1 plan may cite its higher-timeframe scan only through the
        # exact replay and chart capture that established this handoff.
        capture=resolve_snapshot(db,plan.snapshot_id)
        meta=capture[0] if capture else {}
        bookmark=meta.get("decision_replay") or {}
        if plan.symbol=="EURUSD" and plan.timeframe=="M1" and bookmark.get("view")=="primary":
            session=verified_decision_session(db,bookmark["session_id"])
            origin=session["request"].get("london_origin")
            if (origin and origin["signal_reference"]==plan.signal_reference.model_dump()
                    and meta.get("cutoff") is not None and origin["cutoff"]<=meta["cutoff"]):
                return signal
        raise HTTPException(422, "Signal instrument or timeframe differs from the plan")
    return signal


def prior_strategy_save(db, reference, payload):
    row = db.execute("""SELECT o.trade_id, v.payload FROM strategy_plan_origins o
        JOIN plan_versions v ON v.trade_id=o.trade_id AND v.version=1
        WHERE o.run_id=? AND o.case_id=? AND o.cutoff=?""",
        (reference.run_id, reference.case_id, reference.at)).fetchone()
    if row and json.loads(row["payload"]) != payload:
        raise HTTPException(409, "This decision already has a saved plan. Open it to make a revision.")
    return row["trade_id"] if row else None


def insert_initial_plan(db, uid, plan, payload, now):
    pid=_id("PLAN");eid=_id("EVENT")
    db.execute('INSERT INTO trades(id,symbol,direction,status,created_at,updated_at) VALUES(?,?,?,?,?,?)',
        (uid,plan.symbol,plan.direction,'PLANNED',now,now))
    db.execute('INSERT INTO plan_versions VALUES(?,?,?,?,?)',(pid,uid,1,_json(payload),now))
    db.execute('INSERT INTO trade_events VALUES(?,?,?,?,?,?)',
        (eid,uid,1,'PLAN_CREATED',_json({'plan_version':1}),now))


def create_trade(plan:TradePlan)->dict:
    uid=_id('TD');now=utc_now()
    payload=plan.model_dump(mode='json')
    source=None
    reference=plan.strategy_reference
    if reference:
        from . import strategy_plan
        source=strategy_plan.resolve(reference)
        strategy_plan.validate_identity(plan, source)
    with transaction() as db:
        if reference:
            db.execute("BEGIN IMMEDIATE")
            existing=prior_strategy_save(db, reference, payload)
            if existing:
                return get_trade(existing)
        linked_signal(db, plan)
        validate_plan_snapshot(db, plan)
        insert_initial_plan(db, uid, plan, payload, now)
        if reference:
            db.execute('INSERT INTO strategy_plan_origins(run_id,case_id,cutoff,trade_id,evidence) VALUES(?,?,?,?,?)',
                       (reference.run_id,reference.case_id,reference.at,uid,_json(source)))
    return get_trade(uid)


def get_trade(uid:str)->dict:
    t=one('SELECT * FROM trades WHERE id=?',(uid,))
    if not t:raise HTTPException(status_code=404,detail='Trade not found')
    versions=rows('SELECT id,version,payload,created_at FROM plan_versions WHERE trade_id=? ORDER BY version DESC',(uid,))
    t['versions']=[{'id':v['id'],'version':v['version'],'plan':json.loads(v['payload']),'created_at':v['created_at']} for v in versions]
    t['plan']=t['versions'][0]['plan']
    origin=one('''SELECT o.evidence,json_extract(r.payload,'$.input_pin.quote_manifest_sha256') AS manifest_digest
                  FROM strategy_plan_origins o JOIN strategy_midnight_runs r ON r.id=o.run_id
                  WHERE o.trade_id=?''',(uid,))
    if origin:
        from .strategy_midnight import input_kind
        t['strategy_evidence']=json.loads(origin['evidence'])
        t['verified_input_kind']=input_kind({"quote_manifest_sha256": origin["manifest_digest"]})
    recording=one("SELECT decision_id FROM automation_resolutions WHERE trade_id=?", (uid,))
    if recording:
        t["recording_origin"]=dict(kind="RECORDING_SIMULATION", **recording)
    t['events']=[dict(e,payload=json.loads(e['payload'])) for e in rows('SELECT * FROM trade_events WHERE trade_id=? ORDER BY sequence',(uid,))]
    t['reviews']=rows('''SELECT r.id,r.package_id,r.assessment,r.verification,r.created_at FROM ai_reviews r JOIN ai_packages p ON r.package_id=p.id WHERE p.trade_id=? ORDER BY r.created_at DESC''',(uid,))
    t['outcome']=one('SELECT * FROM trade_outcomes WHERE trade_id=?',(uid,))
    return t


def revise(uid:str,plan:TradePlan,expected_version:int|None=None)->dict:
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        trade=db.execute('SELECT status FROM trades WHERE id=?',(uid,)).fetchone()
        if trade is None:raise HTTPException(404,'Trade not found')
        if trade['status'] in ('CLOSED','CANCELLED'):raise HTTPException(409,'Cannot revise a finalized decision')
        if db.execute("SELECT 1 FROM automation_resolutions WHERE trade_id=?", (uid,)).fetchone():
            raise HTTPException(409, "Saved recording decisions are immutable")
        previous=db.execute('SELECT MAX(version) FROM plan_versions WHERE trade_id=?',(uid,)).fetchone()[0]
        source=db.execute('SELECT evidence FROM strategy_plan_origins WHERE trade_id=?',(uid,)).fetchone()
        if source:
            from .strategy_plan import validate_identity
            from .schemas import StrategyPlanReference
            evidence=json.loads(source['evidence'])
            reference=StrategyPlanReference(**{name:evidence[name] for name in ('run_id','case_id','at')})
            if plan.strategy_reference and plan.strategy_reference != reference:
                raise HTTPException(409,'A revision must retain the original strategy decision')
            validate_identity(plan,evidence)
            plan=plan.model_copy(update={'strategy_reference':reference})
        elif plan.strategy_reference:
            raise HTTPException(409,'A revision cannot attach a new strategy decision')
        if expected_version is not None and expected_version != previous:
            raise HTTPException(409,'Plan changed since this draft was opened')
        sequence=db.execute('SELECT MAX(sequence)+1 FROM trade_events WHERE trade_id=?',(uid,)).fetchone()[0]
        linked_signal(db, plan)
        validate_plan_snapshot(db, plan)
        now=utc_now()
        db.execute('INSERT INTO plan_versions VALUES(?,?,?,?,?)',(_id('PLAN'),uid,previous+1,_json(plan.model_dump(mode='json')),now))
        db.execute('INSERT INTO trade_events VALUES(?,?,?,?,?,?)',
            (_id('EVENT'),uid,sequence,'PLAN_REVISED',_json({'previous_version':previous,'new_version':previous+1}),now))
        db.execute('UPDATE trades SET updated_at=?,symbol=?,direction=?,status=? WHERE id=?',
            (now,plan.symbol,plan.direction,'PLANNED',uid))
    return get_trade(uid)


def decline_trade(uid:str,reason:str)->dict:
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        trade=db.execute('SELECT status FROM trades WHERE id=?',(uid,)).fetchone()
        if trade is None:raise HTTPException(404,'Trade not found')
        if db.execute("SELECT 1 FROM plan_paper_events WHERE trade_id=? LIMIT 1",(uid,)).fetchone():
            raise HTTPException(409,"A submitted paper order already exists for this decision")
        if trade['status'] in ('CLOSED','CANCELLED'):raise HTTPException(409,'Decision is already finalized')
        sequence=db.execute('SELECT MAX(sequence)+1 FROM trade_events WHERE trade_id=?',(uid,)).fetchone()[0]
        now=utc_now()
        db.execute("UPDATE trades SET updated_at=?,status='CANCELLED' WHERE id=?",(now,uid))
        db.execute('INSERT INTO trade_events VALUES(?,?,?,?,?,?)',
                   (_id('EVENT'),uid,sequence,'NO_TRADE',_json({'reason':reason}),now))
    return get_trade(uid)


def close_trade(uid:str,outcome:Outcome)->dict:
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        trade=db.execute("SELECT status FROM trades WHERE id=?",(uid,)).fetchone()
        if trade is None:raise HTTPException(404,"Trade not found")
        if db.execute("SELECT 1 FROM automation_resolutions WHERE trade_id=?", (uid,)).fetchone():
            raise HTTPException(409, "Research simulations cannot record realized profit or loss")
        if trade["status"] in ("CANCELLED","CLOSED"):raise HTTPException(409,"Trade already finalized")
        sequence=db.execute("SELECT MAX(sequence)+1 FROM trade_events WHERE trade_id=?",(uid,)).fetchone()[0]
        now=utc_now()
        db.execute('INSERT INTO trade_outcomes VALUES(?,?,?,?,?)',(uid,str(outcome.pnl_usd),str(outcome.result_r),outcome.notes,now))
        db.execute('UPDATE trades SET status=?,updated_at=? WHERE id=?',('CLOSED',now,uid))
        db.execute('INSERT INTO trade_events VALUES(?,?,?,?,?,?)',(_id('EVENT'),uid,sequence,'TRADE_CLOSED',
            _json(outcome.model_dump(mode='json')),now))
    return get_trade(uid)


PRE_TRADE_STATUSES = ("PLANNED", "REVIEWED")


def list_trades(pre_trade_eligible: bool = False):
    where = """WHERE status IN (?, ?) AND NOT EXISTS (
        SELECT 1 FROM plan_paper_events WHERE trade_id=trades.id
    ) AND NOT EXISTS (SELECT 1 FROM automation_resolutions WHERE trade_id=trades.id)""" if pre_trade_eligible else ""
    trades=rows(f'SELECT trades.*,a.decision_id FROM trades LEFT JOIN automation_resolutions a ON a.trade_id=trades.id {where} ORDER BY trades.created_at DESC, trades.id DESC LIMIT 200',
                PRE_TRADE_STATUSES if pre_trade_eligible else ())
    for t in trades:
        decision=t.pop("decision_id")
        if decision:
            t["recording_origin"]=dict(kind="RECORDING_SIMULATION",decision_id=decision)
        p=one('SELECT version,payload FROM plan_versions WHERE trade_id=? ORDER BY version DESC LIMIT 1',(t['id'],))
        t['version']=p['version'];t['plan']=json.loads(p['payload'])
        outcome=one('SELECT pnl_usd,result_r FROM trade_outcomes WHERE trade_id=?',(t['id'],))
        t['outcome']=outcome
    return trades


def trade_journal_page(limit: int, before: str | None) -> dict:
    if before is not None:
        cursor = one("SELECT created_at, id FROM trades WHERE id=?", (before,))
        if cursor is None:
            raise HTTPException(404, "Trade journal cursor was not found")
        where = "WHERE (trade.created_at, trade.id) < (?, ?)"
        params = (cursor["created_at"], cursor["id"])
    else:
        where = ""
        params = ()
    with transaction() as db:
        db.create_function("snapshot_matches_id", 3, _snapshot_matches_id, deterministic=True)
        records = [dict(row) for row in db.execute(f"""
            WITH page AS (
                SELECT trade.id, trade.symbol, trade.direction, trade.status, trade.created_at, trade.updated_at,
                       plan.payload, outcome.pnl_usd, outcome.result_r, outcome.recorded_at,
                       json_extract(plan.payload, '$.snapshot_id') AS snapshot_id
                FROM trades AS trade
                JOIN plan_versions AS plan ON plan.trade_id=trade.id AND plan.version=(
                    SELECT MAX(version) FROM plan_versions WHERE trade_id=trade.id)
                LEFT JOIN trade_outcomes AS outcome ON outcome.trade_id=trade.id
                {where}
                ORDER BY trade.created_at DESC, trade.id DESC LIMIT ?
            )
            SELECT page.*, CASE WHEN json_valid(snapshot.metadata) THEN
                CASE WHEN COALESCE(json_type(snapshot.metadata, '$.decision_replay'), 'null') = 'null'
                     THEN snapshot_matches_id(snapshot.id, snapshot.metadata, snapshot.png) END
                END AS verified_without_replay
            FROM page LEFT JOIN chart_snapshots AS snapshot ON snapshot.id=page.snapshot_id
            ORDER BY page.created_at DESC, page.id DESC
        """, (*params, limit + 1))]
    page = records[:limit]
    for record in page:
        record["plan"] = json.loads(record.pop("payload"))
        snapshot_id = record.pop("snapshot_id")
        verified_without_replay = record.pop("verified_without_replay")
        # Missing and damaged captures retain the action so the user can see the evidence error.
        record["chart_action"] = "REPLAY" if snapshot_id and not verified_without_replay else "INSTRUMENT"
        outcome = {key: record.pop(key) for key in ("pnl_usd", "result_r", "recorded_at")}
        record["outcome"] = outcome if outcome["recorded_at"] is not None else None
    return {"items": page, "next_cursor": page[-1]["id"] if len(records) > limit else None}


def analytics():
    with transaction() as db:
        counts = db.execute("SELECT COUNT(*) AS total, COUNT(CASE WHEN status='PLANNED' THEN 1 END) AS active FROM trades").fetchone()
        closed = db.execute("SELECT result_r, pnl_usd FROM trade_outcomes").fetchall()
    values=[Decimal(outcome['result_r']) for outcome in closed]
    wins=[v for v in values if v>0];losses=[v for v in values if v<0]
    avg=sum(values)/len(values) if values else Decimal(0)
    return {'trades':counts['total'],'active_plans':counts['active'],
      'closed':len(closed),'win_rate':round(len(wins)*100/len(values),1) if values else None,
      'expectancy_r':round(float(avg),3) if values else None,
      'net_pnl_usd':str(sum((Decimal(outcome['pnl_usd']) for outcome in closed),Decimal(0))),
      'profit_factor':round(float(sum(wins)/abs(sum(losses))),2) if losses else None,
      'note':'Manual journal outcomes; not a reconciled broker performance statement'}


def _export_boundary(cutoff, plan, snapshot, signals):
    """The package can be created today. Its market evidence must have been knowable then."""
    issued = datetime.fromisoformat(cutoff)
    bound = issued
    if plan.knowledge_cutoff_utc is not None:
        try:
            when = datetime.fromisoformat(plan.knowledge_cutoff_utc)
            if when.tzinfo is None:
                raise ValueError
        except ValueError:
            raise HTTPException(422, "Plan knowledge cutoff requires a timestamp with an explicit UTC offset")
        bound = min(bound, when)
    if snapshot:
        meta, _, created = snapshot
        if created > cutoff:
            raise HTTPException(422, "Linked chart snapshot occurred after package cutoff")
        at = meta.get("cutoff")
        # Only sources with a defined UTC axis, or an explicit UTC receipt, establish a bound.
        trusted = (meta.get("cutoff_domain") == "UTC" or
                   meta.get("cutoff_domain") is None and meta.get("source") in
                   ("DUKASCOPY_SAVED", "DEMO", "BINANCE_SPOT"))
        if at is not None and (not trusted or meta.get("chart_context") == "RETROSPECTIVE"):
            raise HTTPException(422, "Frozen chart cutoff has no verified UTC clock")
        if at is None and bound < issued:
            raise HTTPException(422, "Retrospective chart has no frozen cutoff for this decision")
        if at is not None:
            if at > bound.timestamp():
                raise HTTPException(422, "Linked chart extends beyond the decision cutoff")
            bound = datetime.fromtimestamp(at, timezone.utc)
        through = [meta.get("chart_evidence_through"), *(lane.get("latest_bar_available_at")
                   for lane in meta.get("lanes", []))]
        if any(t is not None and t > bound.timestamp() for t in through):
            raise HTTPException(422, "Chart candles extend beyond the decision cutoff")
    for signal in signals.values():
        instant = transition_instant(signal)
        if instant is None or instant > bound.timestamp():
            raise HTTPException(422, "Linked signal unavailable at package cutoff")
    return cutoff if bound == issued else bound.astimezone(timezone.utc).isoformat()


def _package_files(t:dict,package_id:str,cutoff:str,evidence_cutoff:str,signals,signal_paths,snapshot)->dict[str,bytes]:
    latest=t['versions'][0]
    plan=latest['plan']; validated=TradePlan.model_validate(plan);risk=evaluate(validated)
    evidence_refs = ['PLAN','RISK','TIMELINE']
    if signals:
        evidence_refs.append("SIGNAL")
    if snapshot is not None:
        evidence_refs.append("CHART_CAPTURE")
    events=t['events']
    # A bad clock must not produce a timeline with silently skipped sequence entries.
    if latest['created_at']>cutoff:
        raise HTTPException(422,'Plan was created after knowledge cutoff')
    if any(event["at"]>cutoff for event in events):
        raise HTTPException(422,"Trade timeline extends beyond knowledge cutoff")
    pieces=[
      '# TRADEFORGE · PRE-TRADE REVIEW',
      f'Package: {package_id} | Trade: {t["id"]} | Plan v{latest["version"]}',
      f'Knowledge cutoff (UTC): {evidence_cutoff}',
      f'Package assembled from the plan and timeline as of {cutoff}',
      '\n## Strict requirements',
      'Evaluate ONLY supplied evidence available at or before cutoff. Challenge assumptions. Do not invent metrics.',
      'Distinguish observation from validated statistical edge. If evidence is insufficient, say INSUFFICIENT_DATA.',
      'Do not provide executable orders. Return JSON matching response/AI_REVIEW_TEMPLATE.json.',
      '\n## Trade plan'
    ]
    for key,value in plan.items():pieces.append(f'- **{key}**: {value}')
    pieces.extend(['\n## Deterministic risk calculation', '```json',json.dumps(risk,indent=2),'```',
      '\n## Event timeline (cutoff filtered)'])
    for event in events:pieces.append(f'- {event["at"]}: {event["kind"]} — {event["payload"]}')
    pieces.extend(['\n## Evidence limitations','- No historical analog dataset is included unless explicitly provided.','- No future price or realized trade outcome is included.',
      '- Broker-specific execution cost and pip value have not been independently verified.'])
    template=ReviewV1(schema_version=1, package_id=package_id, trade_decision_id=t['id'],
      plan_version=latest['version'], review_type='PRE_TRADE', assessment='INSUFFICIENT_DATA',
      findings=[{'summary':'State one evidence-linked finding','evidence_refs':['PLAN','RISK'],'metric_refs':[]}],
      evidence_refs=['PLAN','RISK'], missing_evidence=[], contradictions=[], risk_concerns=[],
      suggested_actions=[], limitations=[]).model_dump(mode="json",exclude={"corrects_review_id"})
    manifest={'schema_version':'1.0.0','package_id':package_id,'trade_decision_id':t['id'],
      'plan_version':latest['version'],'review_type':'PRE_TRADE','knowledge_cutoff_utc':evidence_cutoff,
      'evidence_refs':evidence_refs, 'generated_at':utc_now(),'source':'Local plan only; no verified historical analogs'}
    if signals:
        manifest["signal_evidence"] = signal_paths
        pieces.extend(["\n## Linked signals", *(f"{role}: {path}" for role, path in signal_paths.items())])
    if snapshot is not None:
        pieces.append("\n## User chart capture\nSee data/chart.png and data/chart_metadata.json.")
    files = {**({"data/chart.png":snapshot[1],"data/chart_metadata.json":_json(snapshot[0]).encode()}
              if snapshot is not None else {}),
        **{path: _json(signal).encode() for path, signal in signals.items()}, 'AI_CONTEXT.md':'\n'.join(pieces).encode(),
        'data/trade_plan.json':json.dumps(plan,indent=2).encode(),
        'data/risk_metrics.json':json.dumps(risk,indent=2).encode(),
        'data/timeline.jsonl':'\n'.join(json.dumps(e) for e in events).encode(),
        'response/AI_REVIEW_TEMPLATE.json':json.dumps(template,indent=2).encode()}
    manifest["evidence_snapshot"] = {
        "policy":"SQLITE_READ_SNAPSHOT_V1",
        "through_event_sequence":max((e["sequence"] for e in events),default=0),
        "components_sha256":{name:hashlib.sha256(content).hexdigest() for name,content in files.items()},
    }
    return files | {"manifest.json":json.dumps(manifest,indent=2).encode()}


def export_ai(uid:str, plan_version:int|None=None)->dict:
    with transaction() as db:
        # An explicit read transaction pins the SQLite/WAL view on the first SELECT.
        db.execute("BEGIN")
        trade=db.execute("SELECT status FROM trades WHERE id=?",(uid,)).fetchone()
        cutoff=utc_now()
        if trade is None:
            raise HTTPException(404,"Trade not found")
        if trade["status"] not in PRE_TRADE_STATUSES:
            raise HTTPException(422,"Pre-trade review packages require an open plan")
        if db.execute("SELECT 1 FROM plan_paper_events WHERE trade_id=? LIMIT 1", (uid,)).fetchone():
            raise HTTPException(422, "Pre-trade review requires a decision with no submitted paper fills")
        latest=dict(db.execute(
            "SELECT version,payload,created_at FROM plan_versions WHERE trade_id=? ORDER BY version DESC LIMIT 1",
            (uid,)).fetchone())
        if plan_version is not None and latest["version"] != plan_version:
            raise HTTPException(409,"Plan version changed. Refresh the plan before exporting.")
        latest["plan"]=json.loads(latest.pop("payload"))
        events=[dict(e,payload=json.loads(e["payload"])) for e in db.execute(
            "SELECT * FROM trade_events WHERE trade_id=? ORDER BY sequence",(uid,))]
        plan=TradePlan.model_validate(latest["plan"])
        signal=linked_signal(db,plan)
        snapshot=validate_plan_snapshot(db,plan)
        signals = {"data/signal.json": signal} if signal is not None else {}
        paths = {"plan": "data/signal.json"} if signals else {}
        if snapshot and snapshot[0].get("signal_reference"):
            reference = SignalReference.model_validate(snapshot[0]["signal_reference"])
            path = "data/signal.json"
            if reference != plan.signal_reference:
                if signals:
                    path = "data/signal_chart.json"
                signals[path] = resolve_signal(db, reference)
            paths["snapshot"] = path
        for role, path in paths.items():
            ref = plan.signal_reference if role == "plan" else reference
            revision = signals[path]
            transitions = revision.get("transitions")
            if (not transitions or transitions[-1].get("status") != ref.status
                    or transitions[-1].get("time") is None
                    or revision.get("event_key", ref.event_key) != ref.event_key
                    or revision.get("status", ref.status) != ref.status):
                raise HTTPException(422, "Linked signal revision has no matching transition proof")
        if snapshot:
            try:
                snapshot = (snapshot_clock_metadata(db, snapshot[0]), *snapshot[1:])
                validate_snapshot_clock(db, snapshot[0])
            except HTTPException as exc:
                raise HTTPException(422, exc.detail) from exc
        evidence_cutoff = _export_boundary(cutoff, plan, snapshot, signals)
    package_id=_id("PKG")
    items=_package_files({"id":uid,"versions":[latest],"events":events},package_id,cutoff,evidence_cutoff,signals,paths,snapshot)
    return publish_package(items,package_id,evidence_cutoff,trade_id=uid,plan_version=latest['version'])


def publish_package(items,package_id,cutoff,*,trade_id=None,plan_version=None,replay_session=None):
    path=EXPORT_DIR/f'{package_id}.zip';partial=path.with_suffix('.pending')
    with zipfile.ZipFile(partial,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name,content in items.items():z.writestr(name,content)
    os.replace(partial,path)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    with transaction() as db:
        db.execute('INSERT INTO ai_packages(id,trade_id,plan_version,knowledge_cutoff,location,sha256,created_at) VALUES(?,?,?,?,?,?,?)',
          (package_id,trade_id,plan_version,cutoff,str(path),digest,utc_now()))
        if replay_session is not None:
            db.execute("INSERT INTO recorded_package_sources VALUES(?,?)",(package_id,replay_session))
    return {'package_id':package_id,'sha256':digest,'download_url':f'/research/api/ai/packages/{package_id}/download'}


MAX_PACKAGE_BYTES = 50 * 1024 * 1024


def read_package_bytes(pkg: dict, *, missing_status: int = 409,
                       missing_detail: str = "Package file unavailable",
                       checksum_detail: str = "Package checksum mismatch",
                       max_bytes: int = MAX_PACKAGE_BYTES) -> bytes:
    """Read only the canonical active-root copy of an immutable export."""
    key = pkg["id"]
    filename = f"{key}.zip"
    if (not re.fullmatch(r"PKG-[A-Za-z0-9-]+", key)
            or PureWindowsPath(pkg["location"]).name != filename):
        raise HTTPException(missing_status, missing_detail)
    # The issuing profile's absolute path is provenance, not a portable locator.
    # Keep the catalog row intact and apply the same filename rule as restore.
    try:
        candidate = EXPORT_DIR.resolve() / filename
        info = os.lstat(candidate)
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise HTTPException(missing_status, missing_detail)
        if candidate.resolve(strict=True) != candidate:
            raise HTTPException(missing_status, missing_detail)
        if info.st_size > max_bytes:
            raise HTTPException(413, "Package file exceeds maximum supported size")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(candidate, flags)
        try:
            finfo = os.fstat(fd)
            if not stat.S_ISREG(finfo.st_mode) or finfo.st_nlink != 1:
                raise HTTPException(missing_status, missing_detail)
            if (finfo.st_dev, finfo.st_ino) != (info.st_dev, info.st_ino):
                raise HTTPException(missing_status, missing_detail)
            if finfo.st_size > max_bytes:
                raise HTTPException(413, "Package file exceeds maximum supported size")
            with os.fdopen(fd, "rb") as handle:
                fd = -1
                payload = handle.read(max_bytes + 1)
        finally:
            if fd >= 0:
                os.close(fd)
    except (OSError, RuntimeError):
        raise HTTPException(missing_status, missing_detail) from None
    if len(payload) > max_bytes:
        raise HTTPException(413, "Package file exceeds maximum supported size")
    if hashlib.sha256(payload).hexdigest() != pkg["sha256"]:
        raise HTTPException(409, checksum_detail)
    return payload


def import_ai(data: ReviewV1 | ReviewInput, original: bytes) -> dict:
    pkg=one('SELECT * FROM ai_packages WHERE id=?',(data.package_id,))
    if not pkg:raise HTTPException(404,'AI package not found')
    if pkg['trade_id']!=data.trade_decision_id or pkg['plan_version']!=data.plan_version:
        raise HTTPException(422,'AI response does not match immutable package snapshot')
    if isinstance(data, ReviewV1):
        if data.review_type != "PRE_TRADE":
            raise HTTPException(422, "Review type differs from the exported package")
        payload = read_package_bytes(pkg)
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            metrics = json.loads(archive.read("data/risk_metrics.json"))
            manifest = json.loads(archive.read("manifest.json"))
        if set(data.evidence_refs) - set(manifest["evidence_refs"]):
            raise HTTPException(422, "Review references unsupported evidence")
        for finding in data.findings:
            if set(finding.evidence_refs) - set(data.evidence_refs):
                raise HTTPException(422, "Finding references undeclared evidence")
            if set(finding.metric_refs) - set(metrics):
                raise HTTPException(422, "Finding references unsupported metrics")
            if finding.metric_refs and "RISK" not in finding.evidence_refs:
                raise HTTPException(422, "Metric references require RISK evidence")
            for metric, claimed in finding.metric_claims.items():
                if metric not in finding.metric_refs or not isinstance(metrics[metric], str):
                    raise HTTPException(422, "Numeric claims require a referenced numeric metric")
                if Decimal(claimed) != Decimal(metrics[metric]):
                    raise HTTPException(422, f"Metric claim differs from the exported value: {metric}")
    for f in data.findings if isinstance(data, ReviewInput) else ():
        if not isinstance(f.get('text'),str) or not f['text'].strip() or len(f['text'])>2500:
            raise HTTPException(422,'Finding must include bounded text')
        refs=f.get('evidence_refs')
        if not isinstance(refs,list) or not refs or any(r not in ('PLAN','RISK','TIMELINE') for r in refs):
            raise HTTPException(422,'Finding references unsupported evidence')
        if 'metric_claims' in f:
            raise HTTPException(422,'Unverified numerical metric claims are not permitted')
    return store_review(data,original)


def store_review(data,original):
    target = data.corrects_review_id
    # Preserve the pre-upgrade canonical representation for ordinary duplicates.
    serialized=_json(data.model_dump(exclude={"corrects_review_id"} if target is None else set()))
    uid = _id('REVIEW')
    submission_id = _id("SUBMISSION")
    digest = hashlib.sha256(original).hexdigest()
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        if target:
            parent = db.execute("""SELECT r.package_id,i.status FROM ai_reviews r
                LEFT JOIN ai_review_integrity i ON i.review_id=r.id WHERE r.id=?""",(target,)).fetchone()
            if not parent or parent["package_id"] != data.package_id or parent["status"] != AMBIGUOUS:
                raise HTTPException(422,"Correction requires an ambiguous original in the same package")
        existing = db.execute(
            """SELECT r.id,r.assessment,i.status FROM ai_reviews r LEFT JOIN ai_review_integrity i
               ON i.review_id=r.id WHERE r.package_id=? AND r.response=?""",
            (data.package_id, serialized),
        ).fetchone()
        history = submission_history_available(db)
        if existing:
            if existing["status"] == AMBIGUOUS:
                raise HTTPException(409, f"Ambiguous original: submit a clean review with corrects_review_id={existing['id']}")
            if existing["status"] != CLEAN:
                raise HTTPException(409,"Existing review original cannot be verified")
            uid = existing["id"]
            if not history:
                return {"id": uid, "assessment": existing["assessment"], "verification": "DUPLICATE_IGNORED",
                        "submission_history_available": False}
            same = db.execute("""SELECT 1 WHERE EXISTS (
                SELECT 1 FROM ai_review_originals WHERE review_id=? AND sha256=?
            ) OR EXISTS (
                SELECT 1 FROM ai_review_submissions WHERE review_id=? AND sha256=?
            )""",
                (uid, digest, uid, digest)).fetchone()
            classification = "EXACT_DUPLICATE" if same else "EQUIVALENT_JSON"
            response = {"verification": "DUPLICATE_IGNORED"}
        else:
            classification = "NEW_REVIEW"
            db.execute('INSERT INTO ai_reviews VALUES(?,?,?,?,?,?)',
              (uid,data.package_id,data.assessment,serialized,'STRUCTURE_VALID_CONTENT_UNVERIFIED',utc_now()))
            db.execute("INSERT INTO ai_review_originals VALUES(?,?,?)", (uid, original, digest))
            db.execute("INSERT INTO ai_review_integrity VALUES(?,?,NULL,?)",(uid,CLEAN,target))
            response = {"verification": "STRUCTURE_VALID_CONTENT_UNVERIFIED",
                        "warning": "Free-text findings are not fact-checked by a model or by this importer."}
            if not history:
                return dict(response, id=uid, assessment=data.assessment, submission_history_available=False)
        # Use a per-review cursor so PostgreSQL can page metadata directly
        # without copying every original body to the SQLite rowid adapter.
        sequence = db.execute("""SELECT COALESCE(MAX(sequence),0)+1
            FROM ai_review_submissions WHERE review_id=?""", (uid,)).fetchone()[0]
        db.execute("""INSERT INTO ai_review_submissions
            (id,review_id,sequence,body,sha256,submitted_at,classification) VALUES(?,?,?,?,?,?,?)""",
            (submission_id, uid, sequence, original, digest, utc_now(), classification))
    return dict(response, id=uid, assessment=data.assessment, submission_id=submission_id,
                classification=classification)


def _render_journal(entries:list[dict])->str:
    parts=['# Forex Intraday Trading — Master Learning Journal','',
       '> Append-only logical record in SQLite. This Markdown file is an atomically regenerated materialized view.','']
    for e in entries:
        parts.extend([f'## {e["id"]} · {e["title"]}',f'*{e["created_at"]}*','',e['content'],''])
        if e.get('signal_reference'):
            link = e['signal_reference']
            parts.extend([f'Signal evidence: {link["event_key"]} ({link["status"]})', ''])
        if e.get('plan_reference'):
            reference=e['plan_reference']
            parts.extend([f"Plan: {reference['trade_id']} v{reference['version']}",''])
        if e.get('snapshot_id'):
            parts.extend([f"Chart capture: {e['snapshot_id']}",''])
        if e.get('supersedes'):
            parts.extend([f"Supersedes: {e['supersedes']}",''])
        if e.get('tags'):
            parts.extend(["Tags: "+", ".join(e['tags']),''])
    return '\n'.join(parts)+'\n'


def insert_journal(db, inp):
    n=db.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM journal_entries WHERE kind=?',(inp.kind,)).fetchone()[0]
    uid=f'{inp.kind}-{n:05d}';now=utc_now()
    db.execute('INSERT INTO journal_entries VALUES(?,?,?,?,?,?)',(uid,inp.kind,n,inp.title,inp.content,now))
    if inp.signal_reference:
        db.execute('INSERT INTO journal_signal_links VALUES(?,?,?)',
                   (uid, inp.signal_reference.event_key, inp.signal_reference.status))
    context=inp.model_dump(mode="json",include={"snapshot_id","plan_reference","supersedes","tags"},exclude_none=True)
    context["tags"]=sorted(set(context["tags"]))
    if any(context.values()) or inp.origin:
        stored = {**context, "journal_origin": inp.origin or "JOURNAL_NOTE"}
        db.execute("INSERT INTO journal_entry_context VALUES(?,?)",(uid,_json(stored)))
    return uid,now,context


def journal_add(inp:JournalInput)->dict:
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        resolve_signal(db, inp.signal_reference)
        resolve_snapshot(db, inp.snapshot_id)
        if inp.origin == "CHART_PASS" and (inp.kind != "CHART" or not inp.snapshot_id or inp.plan_reference or inp.supersedes):
            raise HTTPException(422, "A chart pass requires its original chart capture")
        if inp.plan_reference and db.execute("SELECT 1 FROM plan_versions WHERE trade_id=? AND version=?",
                                            (inp.plan_reference.trade_id,inp.plan_reference.version)).fetchone() is None:
            raise HTTPException(422,"Linked plan version unavailable")
        if inp.supersedes:
            if db.execute("SELECT 1 FROM journal_entries WHERE id=?",(inp.supersedes,)).fetchone() is None:
                raise HTTPException(422,"Original journal entry unavailable")
            if db.execute("SELECT 1 FROM journal_entry_context WHERE json_extract(payload,'$.supersedes')=?",
                          (inp.supersedes,)).fetchone():
                raise HTTPException(409,"Journal entry has already been superseded")
        uid,now,context=insert_journal(db,inp)
    journal_materialize()
    return {'id':uid,'kind':inp.kind,'title':inp.title,'content':inp.content,'created_at':now,
            'signal_reference':inp.signal_reference,**context}


def journal_materialize():
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        contents=_render_journal(journal_records("ORDER BY created_at,id"))
        temp=JOURNAL_DIR/'.journal.pending'
        temp.write_text(contents,encoding='utf-8')
        os.replace(temp,JOURNAL_FILE)


def format_journal_entry(entry:dict)->dict:
    key = entry.pop("event_key")
    status = entry.pop("status")
    context = entry.pop("context")
    if key:
        entry["signal_reference"] = {"event_key": key, "status": status}
    if context:
        fields = json.loads(context)
        fields.pop("journal_origin", None)
        entry.update(fields)
    return entry


JOURNAL_FIELDS = "entry.*, link.event_key, link.status, context.payload AS context"
JOURNAL_TABLES = """ FROM journal_entries entry
                   LEFT JOIN journal_signal_links link ON entry.id=link.entry_id
                   LEFT JOIN journal_entry_context context ON entry.id=context.entry_id """
JOURNAL_QUERY = "SELECT " + JOURNAL_FIELDS + JOURNAL_TABLES


def journal_records(order: str):
    return [format_journal_entry(entry) for entry in rows(JOURNAL_QUERY+order)]


def journal_detail(entry_id:str):
    entry=one(JOURNAL_QUERY+"WHERE entry.id=?",(entry_id,))
    if entry is None:
        raise HTTPException(404,"Journal entry unavailable")
    return format_journal_entry(entry)
