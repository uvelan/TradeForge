"""Read-only view of the atomic weekly MT5 diagnostic ledger."""
from datetime import UTC, datetime, timedelta
from functools import lru_cache
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from . import config
from .markets.contracts import FX
from .markets.eligibility import MAX_AGE_MS

MODELS = {'XAUUSD':'Gold','XAGUSD':'Silver',**dict.fromkeys(FX,'Forex')}
CHART = ('path','state','buy','momentum_end','momentum','zone','lower','upper','confirmed',
         'expires','trigger','score','strategy','selected','filter')
ORDER = ('state','entry','stop','target','exit','filled_ms','closed_ms','net_r','mark')


def fields(row, names):
    return {key:row[key] for key in names if key in row}


def route(row,model,symbol):
    item = fields(row,CHART)
    if not isinstance(item['path'],list) or len(item['path'])!=3 or not isinstance(item['state'],str):
        raise ValueError('Invalid chart')
    if item.get('selected') and model.get('symbol')==symbol:
        item.update(decision=model['state'], **fields(model,('floor','raw_score')))
    return item


def markets(scan):
    result=[]
    for symbol,name in MODELS.items():
        if symbol not in scan['setups']:
            continue
        q=scan['quotes'][symbol]
        model=scan['models'][name]
        routes=[route(item,model,symbol) for item in scan['setups'][symbol]]
        if routes:
            result.append(dict(symbol=symbol,model=name,bid=q['bid'],ask=q['ask'],at=q['at'],
                               cutoff=model['cutoff'],eligible=model['eligible'],routes=routes))
    return result


def decisions(scans,trades):
    orders={(p['decided_ms'],p['model'],p['symbol']):p for p in trades}
    active={key for key,p in orders.items() if p['state'] in ('PENDING','OPEN') and p.get('setup')}
    result=[]
    for scan in reversed(scans):
        if not scan.get('setups'):
            continue
        for name,model in scan['models'].items():
            symbol=model.get('symbol')
            if symbol not in MODELS or not model.get('setup'):
                continue
            at=scan['decided_ms']
            event=route(model['setup'],model,symbol)
            event.update(symbol=symbol,model=name,decided_ms=at,cutoff=model['cutoff'])
            key=(at,name,symbol)
            order=orders.get(key)
            active.discard(key)
            if order:
                event['trade']=fields(order,ORDER)
            if len(result)<24 or (order and order['state'] in ('PENDING','OPEN')):
                result.append(event)
        # A price rejection can complete without any admissible signal.
        # Preserve that evidence without implying a model score or a fill.
        for symbol,items in scan['setups'].items():
            if symbol not in MODELS or len(result)>=24:
                continue
            name=MODELS[symbol]
            model=scan['models'][name]
            for item in items:
                if item['state']=='READY' and 'score' not in item and not item.get('selected'):
                    result.append(dict(route(item,model,symbol),symbol=symbol,model=name,
                                       decided_ms=scan['decided_ms'],cutoff=model['cutoff']))
                    if len(result)>=24:
                        break
        if len(result)>=24 and not active:
            break
    return result


@lru_cache(maxsize=1)
def _read(path: Path, modified: int, size: int):
    # The writer replaces the file atomically. Cache only the small projection.
    book=json.loads(path.read_bytes())
    if (book['feed']!='mt5:MetaQuotes-Demo' or book['diagnostic_only'] is not True
            or book['order_authority'] is not False):
        raise ValueError('Unexpected paper source')
    scans,trades=book['scans'],book['trades']
    latest=scans[-1] if scans and scans[-1].get('setups') else None
    return dict(status=book['status'],updated_ms=book['updated_ms'],end_ms=book['end_ms'],
                scan_ms=latest['decided_ms'] if latest else None,scans=len(scans),
                markets=markets(latest) if latest else [],decisions=decisions(scans,trades),
                fills=sum('entry' in p for p in trades),open=sum(p['state']=='OPEN' for p in trades),
                pending=sum(p['state']=='PENDING' for p in trades))


def reversal(version='london-reversal-2'):
    root=config.MARKET_DIR/'ai-data'/'reversals'/version
    try:
        book=json.loads((root/'shadow.json').read_bytes())
        if (book['version']!=version or book['feed']!='mt5:MetaQuotes-Demo'
                or book['order_authority'] is not False or book['diagnostic_only'] is not True):
            raise ValueError('Invalid shadow source')
        view=fields(book,('status','updated_ms','session_ms','history_sessions'))
        if book['observations']:
            view['latest']=fields(book['observations'][-1],ORDER+(
                'hour','side','lower','upper','level','crt','primary_ref','peer_ref',
                'primary_extreme','peer_extreme','signal_ms','filter','post_sweep_m5',
                'smt_source','wick','origin_ms','raid_ms',
                'expected_sweep','actual_sweep','sweep_boundary','sweep_bid',
                'eur_distance','gbp_distance','eur_move','gbp_move',
                'pace1','pace5','pace10','residual_points','required_pace','fill_required_pace',
                'break_target','needed_points','pace_ratio','history_count','history_pool',
                'history_hits','history_stops','history_rate','history_stress','history_verdict','clock_rate'))
        view['studies']=[]
        for folder,feed in ((root,'exness:standard'),(root/'demo','mt5:MetaQuotes-Demo')):
            path=folder/'latest.json'
            if not path.exists():
                continue
            report=json.loads(path.read_bytes())
            if (report['feed']!=feed or report['version']!=version or report['target_r']!=3
                    or report['order_authority'] is not False):
                raise ValueError('Invalid study')
            targets=report.get('target_fills')
            if targets is None and report.get('exposure_veto')==0:
                targets=report['counts'].get('TARGET',0)
            view['studies'].append(dict(feed=feed,passed=report['passed'],
                qualified=report['qualified_months'],**fields(report['five_year'],('trades','net_r','stress_r')),
                **(dict(targets=targets) if targets is not None else {})))
        return view
    except (OSError,KeyError,TypeError,ValueError,IndexError,AttributeError):
        return dict(status='UNAVAILABLE')


_Timestamp = Annotated[int, Field(ge=0, le=253_402_300_799_999)]
_Count = Annotated[int, Field(ge=0, le=2**53 - 1)]
_Cents = Annotated[int, Field(ge=-(2**53 - 1), le=2**53 - 1)]
_Pair = Literal["EURUSD", "GBPUSD", "NZDUSD", "AUDUSD"]
_ArmName = Literal["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L"]
_PaperStatus = Literal["STARTING", "MONITORING", "WAITING_FOR_QUOTES", "DRAINING", "PAUSED", "STOPPED", "STALE"]


def _status(status, stamp, now):
    if stamp > now or (status not in ("COMPLETE", "STOPPED") and now - stamp > 30_000):
        return "STALE"
    return status


class _Event(BaseModel):
    at: _Timestamp
    symbol: _Pair
    status: str = Field(min_length=1, max_length=80)
    reason: str | None = Field(max_length=160)
    detail: str | None = Field(default=None, max_length=1024)
    close_ms: _Timestamp | None = None


class _Rejection(_Event):
    source: _ArmName | Literal["ml", "gemma", "bonsai", "quant"]


class _Arm(BaseModel):
    arm: _ArmName
    attempts: _Count
    fills: _Count
    open: _Count
    pending: _Count
    closed: _Count
    wins: _Count
    net_cents: _Cents
    floating_cents: _Cents | None = None
    mark_ms: _Timestamp | None = None
    drawdown_cents: _Cents
    latest: _Event | None


class _Reviewer(BaseModel):
    count: _Count
    approvals: _Count
    errors: _Count
    waiting_history: _Count = 0
    latency_ms: _Count | None


class _Diagnostic(BaseModel):
    diagnostic_only: Literal[True]
    order_authority: Literal[False]
    updated_ms: _Timestamp


class _Comparison(_Diagnostic):
    status: _PaperStatus
    ready: int = Field(ge=0, le=4)
    setups: _Count
    review_start_ms: _Timestamp
    rejections: list[_Rejection] = Field(max_length=24)
    rows: list[_Arm] = Field(max_length=12)
    reviewers: dict[str, _Reviewer]


class _PaperTrade(BaseModel):
    symbol: _Pair
    side: Literal["BUY", "SELL"]
    opened_ms: _Timestamp
    closed_ms: _Timestamp | None
    cents: _Cents | None
    mark_ms: _Timestamp | None


class _DecisionCounts(BaseModel):
    passed: _Count
    reserved: _Count
    cancelled: _Count
    no_retest: _Count
    invalidated: _Count
    stale: _Count


class _PairRow(BaseModel):
    counts: _DecisionCounts | None = None
    arm: _ArmName
    pending: _Count
    priced: bool
    trades: list[_PaperTrade] = Field(max_length=128)


class _PairBook(BaseModel):
    updated_ms: _Timestamp
    started_ms: _Timestamp
    ready: int = Field(ge=0, le=4)
    status: _PaperStatus
    setups: _Count
    rows: list[_PairRow] = Field(min_length=12, max_length=12)


class _Paired(_Diagnostic):
    current: _PairBook
    trained: _PairBook


def paired(now, control_start):
    """Expose only paired paper trades from this control session, never raw checkpoint data."""
    try:
        path = config.MARKET_DIR / "ai-data" / "fx-candidate" / "paired.json"
        raw = json.loads(path.read_bytes())
        if raw["order_authority"] is not False or raw["diagnostic_only"] is not True:
            return None
        panel = _Paired.model_validate(raw, strict=True)
        if (panel.current.started_ms != control_start or panel.trained.updated_ms != panel.updated_ms
                or not control_start <= panel.trained.started_ms <= panel.updated_ms <= now):
            return None
        for book in (panel.current, panel.trained):
            if (not book.started_ms <= book.updated_ms <= panel.updated_ms
                    or [r.arm for r in book.rows] != list("ABCDEFGHIJKL")):
                return None
            book.status = _status(book.status, book.updated_ms, now)
            for row in book.rows:
                for t in row.trades:
                    if not book.started_ms <= t.opened_ms <= book.updated_ms:
                        return None
                    if t.closed_ms is not None:
                        if not t.opened_ms <= t.closed_ms <= book.updated_ms or t.cents is None or t.mark_ms is not None:
                            return None
                    elif (book.status == "STALE" or now-book.updated_ms > MAX_AGE_MS
                          or t.mark_ms is None or t.cents is None
                          or not max(t.opened_ms, now-MAX_AGE_MS) <= t.mark_ms <= panel.updated_ms):
                        t.mark_ms = t.cents = None
                        row.priced = False
        return panel.model_dump()
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        return None


def comparison(now, *, overnight=False):
    folder = "fx-overnight" if overnight else "fx-comparison"
    path = config.MARKET_DIR / "ai-data" / folder / "status.json"
    try:
        panel = project_comparison(json.loads(path.read_bytes()), now, overnight=overnight)
        if panel and overnight and (pair := paired(now, panel["review_start_ms"])):
            panel["paired"] = pair
        return panel
    except (OSError, ValueError, RecursionError):
        return None


def project_comparison(data, now, *, overnight=False):
    try:
        if (type(data["version"]) is not int or data["version"] not in ((3,) if overnight else (1, 2))
                or data["order_authority"] is not False or data["diagnostic_only"] is not True):
            return None
        if not isinstance(data.get("rejections", []), list):
            return None
        arms = {1: "ABCD", 2: "ABCDEF", 3: "ABCDEFGHIJKL"}[data["version"]]
        names = ("ml", "gemma", "bonsai", "quant") if overnight else ("ml", "gemma", "bonsai")
        # Whitelist the reviewer names and drop all other worker metadata.
        public = dict(data, reviewers={k: data["reviewers"][k] for k in names},
                      review_start_ms=data.get("review_start_ms", data.get("started_ms", data["updated_ms"])),
                      rejections=data.get("rejections", [])[:24])
        panel = _Comparison.model_validate(public, strict=True)
        if ([r.arm for r in panel.rows] != list(arms) or any(r.wins > r.closed for r in panel.rows)
                or any(r.source not in (*arms, *names) for r in panel.rejections)
                or any(v.errors + v.approvals + v.waiting_history > v.count
                       or (v.waiting_history and name != "quant") for name, v in panel.reviewers.items())):
            return None
        status = _status(panel.status, panel.updated_ms, now)
        for row in panel.rows:
            if not overnight:
                row.floating_cents = row.mark_ms = None
            elif not row.open:
                # Older workers never sent marks. A flat book has no floating exposure.
                if row.floating_cents not in (None, 0) or row.mark_ms is not None:
                    return None
                if "floating_cents" not in row.model_fields_set:
                    row.floating_cents = 0
            elif (status == "STALE" or row.floating_cents is None or row.mark_ms is None
                  or not now - MAX_AGE_MS <= row.mark_ms <= panel.updated_ms <= now):
                row.floating_cents = row.mark_ms = None
        return dict(panel.model_dump(), status=status)
    except (KeyError, ValueError, TypeError, RecursionError):
        return None


class _ReplayEntry(BaseModel):
    symbol: _Pair
    side: Literal["BUY", "SELL"]
    entry_ms: _Timestamp
    entry: _Count
    sl: _Count
    tp: _Count
    mark_ms: _Timestamp
    mark: _Count
    outcome: Literal["OPEN", "SL", "TP"]
    exit: _Count | None
    net_cents: _Cents


class _MarkedBook(BaseModel):
    arm: _ArmName
    open: _Count
    closed: _Count
    realized_cents: _Cents
    floating_cents: _Cents | None
    net_cents: _Cents | None


class _Rejected(_Diagnostic):
    status: Literal["MONITORING", "WAITING_FOR_QUOTES", "COMPLETE", "PAUSED", "STALE"]
    paper_status: _PaperStatus
    paper_ms: _Timestamp
    tp: _Count
    sl: _Count
    open: _Count
    realized_cents: _Cents
    net_cents: _Cents
    liquidation_cents: _Cents
    rows: list[_ReplayEntry] = Field(min_length=8, max_length=8)
    paper: list[_MarkedBook] = Field(min_length=6, max_length=6)


def rejected_panel(now):
    path = config.MARKET_DIR / "ai-data" / "fx-comparison" / "rejected-panel.json"
    try:
        data = json.loads(path.read_bytes())
        if data["diagnostic_only"] is not True or data["order_authority"] is not False:
            return None
        watch = _Rejected.model_validate(data, strict=True)
        if [p.arm for p in watch.paper] != list("ABCDEF"):
            return None
        outcomes = [row.outcome for row in watch.rows]
        if ((watch.open, watch.tp, watch.sl) != tuple(outcomes.count(k) for k in ("OPEN", "TP", "SL"))
                or (watch.status == "COMPLETE") != (watch.open == 0)
                or any(row.mark_ms < row.entry_ms or (row.exit is None) != (row.outcome == "OPEN")
                       for row in watch.rows)):
            return None
        # A finished replay may retain a paper snapshot whose worker has stopped updating.
        # A paused replay is a frozen observation with no expected heartbeat.
        status = ("PAUSED" if watch.status == "PAUSED" and watch.updated_ms <= now
                  else _status(watch.status, watch.updated_ms, now))
        return dict(watch.model_dump(), status=status,
                    paper_status=_status(watch.paper_status, watch.paper_ms, now))
    except (OSError, KeyError, ValueError, TypeError, RecursionError):
        return None


def snapshot(now):
    day=datetime.fromtimestamp(now/1000,UTC).date()
    monday=day-timedelta(days=day.weekday())
    path=config.MARKET_DIR/'ai-data'/'paper-diagnostics'/str(monday)/'book.json'
    try:
        info=path.stat()
        view=_read(path,info.st_mtime_ns,info.st_size)
    except FileNotFoundError:
        view=dict(status='NO_SESSION',markets=[],decisions=[],scans=0,fills=0,open=0,pending=0)
    return dict(view,now=now,order_authority=False,diagnostic_only=True,comparison=comparison(now),overnight=comparison(now,overnight=True),
                rejected=rejected_panel(now),reversal=reversal(),
                candidate=reversal('london-reversal-3'),structure=reversal('london-reversal-4'),
                momentum=reversal('london-reversal-5'),persistence=reversal('london-reversal-6'),
                discovery=reversal('london-reversal-7'))
