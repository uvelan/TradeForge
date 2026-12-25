"""Read-only view of the atomic weekly MT5 diagnostic ledger."""
from datetime import UTC, datetime, timedelta
from functools import lru_cache
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from . import config
from .markets.contracts import FX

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


class _Event(BaseModel):
    at: int
    symbol: str
    status: str
    reason: str | None
    detail: str | None = None
    close_ms: int | None = None


class _Rejection(_Event):
    source: Literal["A", "B", "C", "D", "E", "F", "ml", "gemma", "bonsai"]


class _Arm(BaseModel):
    arm: Literal["A", "B", "C", "D", "E", "F"]
    attempts: int
    fills: int
    open: int
    pending: int
    closed: int
    wins: int
    net_cents: int
    drawdown_cents: int
    latest: _Event | None


class _Reviewer(BaseModel):
    count: int
    approvals: int
    errors: int
    latency_ms: int | None


class _Reviewers(BaseModel):
    model_config = ConfigDict(strict=True)
    ml: _Reviewer
    gemma: _Reviewer
    bonsai: _Reviewer


class _ComparisonPayload(BaseModel):
    model_config = ConfigDict(strict=True)
    version: Literal[1, 2]
    order_authority: Literal[False]
    diagnostic_only: Literal[True]
    status: str
    updated_ms: int
    ready: int
    setups: int
    review_start_ms: int
    rows: list[_Arm]
    reviewers: _Reviewers

    @field_validator("version", mode="before")
    @classmethod
    def _strict_version(cls, value):
        if type(value) is not int or value not in (1, 2):
            raise ValueError("version must be strict int 1 or 2")
        return value

    @field_validator("order_authority", mode="before")
    @classmethod
    def _strict_order_authority(cls, value):
        if value is not False:
            raise ValueError("order_authority must be False")
        return value

    @field_validator("diagnostic_only", mode="before")
    @classmethod
    def _strict_diagnostic_only(cls, value):
        if value is not True:
            raise ValueError("diagnostic_only must be True")
        return value


def comparison(now):
    path = config.MARKET_DIR/"ai-data"/"fx-comparison"/"status.json"
    try:
        return project_comparison(json.loads(path.read_bytes()),now)
    except (OSError, ValueError):
        return None


def project_comparison(data, now):
    try:
        if not isinstance(data, dict):
            return None
        fallback_start = data.get("review_start_ms", data.get("started_ms", data.get("updated_ms")))
        parsed = _ComparisonPayload.model_validate({**data, "review_start_ms": fallback_start}, strict=True)
        arms = {1:list("ABCD"), 2:list("ABCDEF")}[parsed.version]
        if [r.arm for r in parsed.rows] != arms:
            return None
        raw_rejections = data.get("rejections", [])
        if not isinstance(raw_rejections, list):
            return None
        status = parsed.status
        if status != "STOPPED" and not 0 <= now-parsed.updated_ms <= 30000:
            status = "STALE"
        return dict(status=status, updated_ms=parsed.updated_ms, ready=parsed.ready, setups=parsed.setups,
                    order_authority=False, diagnostic_only=True,
                    review_start_ms=parsed.review_start_ms,
                    rejections=[_Rejection.model_validate(r,strict=True).model_dump()
                                for r in raw_rejections[:24]],
                    rows=[r.model_dump() for r in parsed.rows],
                    reviewers={k:getattr(parsed.reviewers, k).model_dump()
                               for k in ("ml", "gemma", "bonsai")})
    except (OSError, KeyError, ValueError, TypeError):
        return None


class _ReplayEntry(BaseModel):
    symbol: Literal["EURUSD","GBPUSD","NZDUSD","AUDUSD"]
    side: Literal["BUY","SELL"]
    entry_ms: int
    entry: int
    sl: int
    tp: int
    mark_ms: int
    mark: int
    outcome: Literal["OPEN","SL","TP"]
    exit: int | None
    net_cents: int


class _MarkedBook(BaseModel):
    arm: Literal["A","B","C","D","E","F"]
    open: int
    closed: int
    realized_cents: int
    floating_cents: int | None
    net_cents: int | None


class _RejectedPanelPayload(BaseModel):
    model_config = ConfigDict(strict=True)
    diagnostic_only: Literal[True]
    order_authority: Literal[False]
    status: str
    paper_status: str
    updated_ms: int
    paper_ms: int
    tp: int
    sl: int
    open: int
    realized_cents: int
    net_cents: int
    liquidation_cents: int
    rows: list[_ReplayEntry]
    paper: list[_MarkedBook]

    @field_validator("diagnostic_only", mode="before")
    @classmethod
    def _strict_diagnostic_only(cls, value):
        if value is not True:
            raise ValueError("diagnostic_only must be True")
        return value

    @field_validator("order_authority", mode="before")
    @classmethod
    def _strict_order_authority(cls, value):
        if value is not False:
            raise ValueError("order_authority must be False")
        return value


def rejected_panel(now):
    path = config.MARKET_DIR/"ai-data"/"fx-comparison"/"rejected-panel.json"
    try:
        data = json.loads(path.read_bytes())
        parsed = _RejectedPanelPayload.model_validate(data, strict=True)
        if len(parsed.rows) != 8 or [p.arm for p in parsed.paper] != list("ABCDEF"):
            return None
        fields = ("updated_ms","paper_ms","tp","sl","open","realized_cents","net_cents","liquidation_cents")
        status = parsed.status
        if status != "COMPLETE" and not 0 <= now-parsed.updated_ms <= 30000:
            status = "STALE"
        return dict({k:getattr(parsed, k) for k in fields}, status=status,paper_status=parsed.paper_status,
                    diagnostic_only=True,order_authority=False,
                    rows=[r.model_dump() for r in parsed.rows],
                    paper=[p.model_dump() for p in parsed.paper])
    except (OSError,KeyError,ValueError,TypeError):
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
    return dict(view,now=now,order_authority=False,diagnostic_only=True,comparison=comparison(now),
                rejected=rejected_panel(now),reversal=reversal(),
                candidate=reversal('london-reversal-3'),structure=reversal('london-reversal-4'),
                momentum=reversal('london-reversal-5'),persistence=reversal('london-reversal-6'),
                discovery=reversal('london-reversal-7'))
