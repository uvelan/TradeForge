"""Local research inventory. Only the opt-in collector accesses remote historical files."""
import asyncio
import json
import logging
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from threading import Event, Lock, Thread

from fastapi import APIRouter
from pydantic import Field

from scripts import ai_index, ai_train
from scripts.ai_history import ROOT, SYMBOLS, months, save, window
from .. import db
from . import acquisition, mnq_archive, providers, sources
from .contracts import Input, check

router = APIRouter(prefix='/data-center')
policy = ROOT / 'schedule.json'
state = ROOT / 'collector.json'
india_job = ROOT / 'india.json'
busy = Lock()
fitting = Event()
searching = Event()
halt = Event()


def read(path):
    return json.loads(path.read_bytes()) if path.exists() else {}


def next_search(job):
    if job.get('passed') or not job.get('end'):
        return None
    interval=1 if job.get('periods') else 7
    return str(date.fromisoformat(job['end'])+timedelta(days=interval if job.get('complete') else 0))


def search_due(report,job):
    if job.get('passed') or report.get('errors') or report.get('interrupted') or report.get('running'):
        return False
    if not job.get('complete'):
        return True
    if report['end']<next_search(job):
        return False
    # A moving archive boundary alone is not proof that new quotes arrived.
    after=datetime.combine(date.fromisoformat(job['end'])+timedelta(days=1),
                           datetime.min.time(),UTC).timestamp()*1000
    fresh={r['symbol'] for r in report['done'] if r.get('last',0)>=after}
    return fresh.issuperset(SYMBOLS)


def latest_search():
    return (read(ROOT/'walk-forward'/'current.json') or read(ROOT/'search'/'current.json')
            or dict(periods=36,models=[]))


def search_status():
    base=ROOT/'search'
    job=latest_search()
    if job.get('running') and not searching.is_set():
        try:
            with closing(sqlite3.connect(ROOT/'lease.sqlite3',timeout=0)) as lease:
                lease.execute('BEGIN IMMEDIATE')
                job.update(running=False,error='Search interrupted')
        except sqlite3.OperationalError:
            pass
    enabled=read(base/'schedule.json').get('enabled',False) and not job.get('passed',False)
    return dict(job,enabled=enabled,next_end=next_search(job) if enabled else None)


def after_sync(report):
    base=ROOT/'search'
    job=latest_search()
    if not read(base/'schedule.json').get('enabled') or not search_due(report,job):
        return
    searching.set()
    try:
        if job.get('periods'):
            from scripts import ai_walk_forward
            result=ai_walk_forward.run(ROOT)
        else:
            from scripts import ai_search
            result=ai_search.run(ROOT)
        if result.get('passed'):
            save(base/'schedule.json',dict(enabled=False))
    except Exception:
        logging.exception('Model search failed')
    finally:
        searching.clear()


def collect():
    try:
        result = ai_index.build(stop=halt)
        if not halt.is_set():
            rejected = mnq_archive.scan()
            save(state, dict(day=result['end'], rejected=rejected, error=None))
            after_sync(result)
    except Exception as exc:
        logging.exception('Local historical collection failed')
        save(state, dict(day=str(window()[1]), error=type(exc).__name__))
    finally:
        busy.release()


def launch(*, training=False, target_r=None):
    if not busy.acquire(blocking=False):
        return False
    try:
        if training:
            fitting.set()
            Thread(target=fit_models,args=(target_r,),daemon=True,name='model-training').start()
        else:
            Thread(target=collect, daemon=True, name='history-collector').start()
    except Exception:
        fitting.clear()
        busy.release()
        raise
    return True


def fit_models(target_r):
    problem = ROOT/'training'/'error.json'
    try:
        save(problem,{})
        ai_train.train(ROOT,target_r=target_r)
    except Exception as exc:
        logging.exception('Model training failed')
        save(problem,dict(error=type(exc).__name__))
    finally:
        fitting.clear()
        busy.release()


def training_status():
    base = ROOT/'training'
    job = read(base/'current.json')
    if job.get('running') and not fitting.is_set():
        # The command line shares the same lease. A process crash releases it.
        try:
            with closing(sqlite3.connect(ROOT/'lease.sqlite3',timeout=0)) as lease:
                lease.execute('BEGIN IMMEDIATE')
                job.update(running=False,error='Training interrupted. Start a new run.')
        except sqlite3.OperationalError:
            pass
    if fitting.is_set() and not job.get('running'):
        return dict(running=True,models=[])
    return dict(job, **read(base/'error.json'))


async def supervise(stop):
    halt.clear()
    try:
        while not stop.is_set():
            try:
                if (read(policy).get('enabled') and datetime.now(UTC).hour>=3
                        and read(state).get('day')!=str(window()[1])):
                    launch()
            except Exception:
                logging.exception('History schedule unavailable')
            try:
                await asyncio.wait_for(stop.wait(), timeout=60)
            except TimeoutError:
                pass
    finally:
        halt.set()


class Schedule(Input):
    enabled: bool


@router.post('/schedule')
def schedule(spec: Schedule):
    save(policy, spec.model_dump())
    return spec


@router.post('/search-schedule')
def search_schedule(spec: Schedule):
    save(ROOT/'search'/'schedule.json',spec.model_dump())
    return spec


@router.post('/sync')
def sync():
    check(launch(), 'Collection or training is already running',409)
    return dict(started=True)


class TrainingRequest(Input):
    target_r: float | None = Field(default=None,ge=1,le=5,allow_inf_nan=False)


@router.post('/train')
def start_training(request: TrainingRequest | None = None):
    check(not busy.locked() and not training_status().get('running') and not search_status().get('running'),
          'Collection or training is already running',409)
    try:
        ai_train.ft.check_index(read(ROOT/'index.json'))
    except (KeyError,ValueError,TypeError):
        check(False,'Complete a five-year archive sync before training',409)
    check(launch(training=True,target_r=request.target_r if request else None),
          'Collection or training is already running',409)
    return dict(started=True)


@router.post('/india')
def india(stock: sources.Stock):
    sources.token()
    job = acquisition.enqueue(acquisition.Request(kind='INDIA', incremental=True, assets=[stock],
        start=str(max(date(2022,1,1),window()[0])), end=str(window()[1])))
    save(india_job,dict(job=job['job'], symbol=stock.symbol, venue=stock.venue))
    return dict(job=job['job'])


def summarize(report):
    start, end = window()
    if report:
        start,end = date.fromisoformat(report['start']),date.fromisoformat(report['end'])
    labels = [f'{m:%Y-%m}' for m in months(start,end)][::-1]
    rows = []
    for symbol in SYMBOLS:
        records = sorted((r for r in report.get('done',[]) if r['symbol']==symbol),key=lambda r:r['month'])
        missing = [day for r in records for day in r['missing']]
        folder = ROOT/'alternate'/'mt5'
        alternate = [day for day in missing if (folder/f'{symbol}-{day}.json').is_file()
                     and (folder/f'{symbol}-{day}.minutes.parquet').is_file()]
        rows.append(dict(symbol=symbol,months=[r['month'] for r in records],
                         ticks=sum(r['ticks'] for r in records),bars=sum(r['bars'] for r in records),
                         first=records[0]['first'] if records else None,last=records[-1]['last'] if records else None,
                         missing=missing,alternate=alternate,
                         failures=[r for r in report.get('errors',[]) if r['symbol']==symbol]))
    return dict(start=str(start),end=str(end),months=labels,rows=rows,updated=report.get('updated'),
                total=report.get('total',len(labels)*len(rows)), interrupted=bool(report.get('interrupted')))


@router.get('')
def inventory():
    report = read(ROOT/'index.json')
    data = summarize(report)
    saved = read(india_job)
    if saved:
        task = acquisition.progress(saved['job'])
        saved.update(counts=task['counts'], follow=task['follow'])
    local = db.rows("""SELECT venue,provider,COUNT(DISTINCT symbol) symbols,MIN(day) first_day,
                     MAX(day) last_day,SUM(count) bars FROM market_hours WHERE venue IN ('NSE','BSE')
                     GROUP BY venue,provider ORDER BY venue,provider""")
    training=training_status()
    studies=[read(ROOT/'replications'/key/'comparison.json')
             for key in ('mt5-202512-202605','mt5-202606-202612','201601-201812','to-20211219','201901-202110')]
    training['studies']=[r for r in studies if r]
    if studies[-1]:
        training['replication']=studies[-1]
    return dict(**data, running=busy.locked() and not fitting.is_set() and not searching.is_set(),
                training=training, search=search_status(),
                daily=bool(read(policy).get('enabled')),
                collector=read(state), india=local, job=saved, upstox=bool(providers.env('UPSTOX_ACCESS_TOKEN')),
                contracts=mnq_archive.status())
