"""Fit challengers in their own directory, without updating any paper model pointer."""
from contextlib import closing
from datetime import date, timedelta
import sqlite3
import time
from uuid import uuid4

from scripts import ai_cost_fit, ai_timing_fit, ai_search as search, ai_walk_forward as wf
from scripts.ai_features import check_index, inventory_id
from scripts.ai_history import ROOT, SYMBOLS, save
from scripts.ai_replication import read
from scripts.ai_train import EPOCH, GROUPS, now


def due(index, previous):
    if index.get('running') or index.get('errors') or index.get('interrupted') or previous.get('passed'):
        return False
    if not previous:
        return True
    if index['end'] <= previous['end']:
        return False
    boundary = (date.fromisoformat(previous['end'])+timedelta(days=1)-EPOCH).days*86400000
    return {r['symbol'] for r in index['done'] if r.get('last',0)>=boundary}.issuperset(SYMBOLS)


def latest(root, learner):
    path = root/'challengers'/learner.__name__.split('.')[-1]/'current.json'
    return read(path) if path.exists() else {}


def study(root=ROOT, learner=ai_cost_fit):
    with closing(sqlite3.connect(root/'lease.sqlite3', timeout=0)) as lease:
        lease.execute('BEGIN IMMEDIATE')
        cache = root/'walk-forward'/'setups'
        index = read(root/'index.json')
        check_index(index)
        prior = latest(root, learner)
        if prior.get('complete') and not due(index,prior):
            return prior
        if inventory_id(read(cache/'source.json')) != inventory_id(index):
            raise ValueError('The setup archive must match the current verified inventory')
        dates = wf.windows(index['end'])
        base = root/'challengers'/learner.__name__.split('.')[-1]
        folder = base/uuid4().hex
        save(folder/'source.json',index)
        job = dict(run=folder.name, started=now(), running=True, complete=False, passed=False,
                   learner=learner.__name__, candidates=learner.LEARNERS, test=wf.stamp(dates[0]),
                   end=index['end'], max_dd=search.MAX_DD, target_r=search.COSTS.target_r, models=[])

        def publish():
            job['updated'] = now()
            save(folder/'summary.json',job)
            save(base/'current.json',job)

        print(folder, flush=True)
        publish()
        try:
            for name,symbols in GROUPS.items():
                state = dict(name=name,stage='Preparing',fits=0,checks=0,folds=[])
                job['models'].append(state)
                publish()
                if hasattr(learner,'load_data'):
                    rows = learner.load_data(root,index,symbols)
                else:
                    rows = search.load_rows(root,index,cache/name,symbols,date.fromisoformat(index['start']))
                if hasattr(learner, 'enrich'):
                    subset = learner.enrich(root, index, rows, symbols)
                    if subset is not None:
                        rows = subset
                        del subset
                state.update(stage='Retraining', rows=len(rows))
                publish()
                wf.walk(root,index,folder,name,symbols,rows,dates,state,publish,learner=learner)
                del rows
            wf.export_run(folder,job)
            job.update(complete=True, passed=all(m['passed'] for m in job['models']))
            return job
        finally:
            job['running'] = False
            publish()


def watch(root=ROOT):
    """Follow the existing opt-in archive sync. Never resample a failed history."""
    from scripts import ai_chart_fit, ai_retest_fit
    learners = (ai_cost_fit, ai_timing_fit, ai_chart_fit, ai_retest_fit)
    base = root/'challengers'
    base.mkdir(exist_ok=True)
    with closing(sqlite3.connect(base/'watch.sqlite3',timeout=0)) as lock:
        lock.execute('BEGIN IMMEDIATE')
        while True:
            state = 'WAITING_FOR_NEW_QUOTES'
            pause = 60
            try:
                index = read(root/'index.json')
                job = read(root/'walk-forward'/'current.json')
                if job.get('passed') or any(latest(root,m).get('passed') for m in learners):
                    state = 'PASSED'
                elif not read(root/'search'/'schedule.json').get('enabled'):
                    state = 'PAUSED'
                elif (not job.get('complete') or job['end'] != index['end'] or
                      inventory_id(read(root/'walk-forward'/'setups'/'source.json')) != inventory_id(index)):
                    state = 'WAITING_FOR_VERIFIED_SETUPS'
                else:
                    for learner in learners:
                        previous = latest(root,learner)
                        if due(index,previous):
                            save(base/'watch.json',dict(state='TRAINING',learner=learner.__name__,updated=now()))
                            result = study(root,learner)
                            if result.get('passed'):
                                state = 'PASSED'
                                break
            except sqlite3.OperationalError as exc:
                if 'locked' not in str(exc):
                    raise
                state = 'WAITING_FOR_ARCHIVE'
                pause = 10
            save(base/'watch.json',dict(state=state,updated=now(),
                                       learners=[m.__name__ for m in learners]))
            if state == 'PASSED':
                return
            time.sleep(pause)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--timing', action='store_true')
    actions.add_argument('--charts', action='store_true')
    actions.add_argument('--retests', action='store_true')
    actions.add_argument('--watch', action='store_true')
    args = parser.parse_args()
    if args.watch:
        watch()
    elif args.charts:
        from scripts import ai_chart_fit
        study(learner=ai_chart_fit)
    elif args.retests:
        from scripts import ai_retest_fit
        study(learner=ai_retest_fit)
    else:
        study(learner=ai_timing_fit if args.timing else ai_cost_fit)
