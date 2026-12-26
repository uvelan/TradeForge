"""Read-only inference for v6 across the nine MetaQuotes demo instruments."""
from datetime import date
import math
from uuid import UUID

from scripts import boosting
import numpy as np
import pandas as pd

from scripts import ai_entries as entry, ai_features as ft, ai_opportunities as op
from scripts import ai_risk as risk, ai_selector as selector
from scripts import ai_top_down as charts
from scripts.ai_cross_feed import BASE, FEED
from scripts.ai_execution import Costs
from scripts.ai_feed_replay import project, verify
from scripts.ai_history import ROOT, SYMBOLS
from scripts.ai_paper import session_fits
from scripts.ai_replication import read
from scripts.ai_train import GROUPS


def restore(root=ROOT):
    folder = root/'training'
    run = UUID(read(folder/'latest.json')['run']).hex
    folder = folder/run
    job = read(folder/'run.json')
    if (job['run'] != run or job['running'] or job['engine'] != 'strategy-v6'
            or job['target_r'] != 2 or date.fromisoformat(job['end']) >= pd.Timestamp.now('UTC').date()):
        raise ValueError('Requires a completed, earlier v6 2R run')
    if job.get('model_format') != boosting.FORMAT:
        raise ValueError('Retrain the legacy policy with XGBoost before scoring')
    models = {}
    for name, symbols in GROUPS.items():
        path = folder/name
        meta = read(path/'evaluation.json')
        if (read(path/'dataset.json')['symbols'] != list(symbols) or not meta['balanced']
                or meta['entry']['kind'] != entry.kind(symbols)):
            raise ValueError('Model inputs changed')
        objective = {entry.FOREX: 'lambdarank', entry.SILVER: 'multiclass', entry.GOLD: 'regression'}[entry.kind(symbols)]
        heads = []
        for key in ('model', 'exit'):
            file = path/(key+'.ubj')
            head = boosting.load(file, meta[key+'_sha256'], scope=','.join(symbols))
            if head.feature_name() != meta['inputs'] or head.objective != objective:
                raise ValueError('Model objective or feature order changed')
            heads.append(head)
        if meta['holdout']['management'] == 'Fixed':
            heads[1] = None
        models[name] = dict(heads=heads, meta=meta)
    return run, models


def tail(series, size):
    t, d = series
    return t[-size:], {k: v[-size:] for k, v in d.items()}


def candidates(name, model, history, minute=None, setups=None):
    """Only the warm-up pass computes outcomes, always on a separate prior archive."""
    symbols = GROUPS[name]
    chunks = []
    pending = {}
    for i, s in enumerate(symbols):
        for pair, (parent, width) in enumerate(ft.PAIRS):
            if minute is not None and minute % width:
                continue
            routes = []
            if setups is not None:
                routes = [r for r in setups[s] if r['state']=='READY'
                          and charts.pair_for(r['path']) == pair]
                if not routes:
                    continue
            size = max(600, 12*parent)
            t, d = history[s] if minute is None else tail(history[s], size)
            peer = history[op.PEERS[s]]
            if minute is not None:
                peer = tail(peer, size)
            trace = {} if routes else None
            rows = op.opportunities(s, i, pair, t, d, *peer, Costs(), 0,
                                    balanced=True, decision_minute=minute,trace=trace)
            if rows is None or rows.empty:
                for route in routes:
                    route['filter']=trace.get('filter','MISSING_FEATURES')
                continue
            if routes:
                rows = rows.loc[rows.buy.isin({r['buy'] for r in routes})].copy()
                if rows.empty:
                    for route in routes:
                        route['filter']='OPPOSITE_PATTERN'
                    continue
            risk.context(rows, t, d)
            allowed = risk.admissible(rows)
            if routes and not allowed.any():
                reason = ('WIDE_SPREAD' if rows.spread_ratio.min()>1.75 else
                          'LOW_COVERAGE' if rows.coverage60.max()<risk.LIMITS['minimum_coverage'] else
                          'RISK_FILTER')
                for route in routes:
                    route['filter']=reason
            rows = rows[allowed].copy()
            if len(rows):
                chunks.append(rows)
                if routes:
                    pending[i,pair]=routes
    if not chunks:
        return pd.DataFrame()
    frame = pd.concat(chunks, ignore_index=True)
    if name != 'Gold':
        entry.relative_moves(frame, symbols, history.__getitem__ if minute is None else
                             lambda s: tail(history[s], 65))
        frame = frame.dropna(subset=entry.RELATIVE).reset_index(drop=True)
        if pending:
            present=set(zip(frame.symbol,frame.pair))
            for key,routes in pending.items():
                if key not in present:
                    for route in routes:
                        route['filter']='MISSING_PEER'
    if frame.empty:
        return frame
    meta = model['meta']
    project(frame, meta['regimes'])
    scores = selector.predictions(*model['heads'], frame, stable=True, entry=meta['entry'])
    if not np.isfinite(scores.score).all():
        raise ValueError('Invalid model score')
    if setups is not None:
        # Multiple families may fire on one candle. Their prior-day corrections
        # differ, so no family can be discarded using the raw score alone.
        return scores
    return scores.sort_values(['minute', 'symbol', 'score'], ascending=[True, True, False],
                              kind='stable').drop_duplicates(['minute','symbol'])


def warmup(models, day, extend):
    index = read(BASE/'index.json')
    verify(index)
    if date.fromisoformat(index['end']) >= day:
        raise ValueError('Overlapping warm-up data')
    history = {s: ft.history(BASE, index, s) for s in SYMBOLS}
    extend(history)
    for name, model in models.items():
        scores = candidates(name, model, history)
        for (i, pair, manage), rows in scores.groupby(['symbol', 'pair', 'manage']):
            s = GROUPS[name][i]
            outcome = op.outcomes(s, *history[s], rows, ft.PAIRS[pair][1], Costs(), manage)
            for k in ('net_r', 'reason'):
                scores.loc[rows.index, k] = outcome[k]
        model['prior'] = scores[['minute', 'pair', 'strategy', 'score', 'net_r', 'reason']]
        print('Prior demo observations', name, len(scores), flush=True)
    return history


def forecast(name, model, history, minute, setups=None):
    best = candidates(name, model, history, minute, setups)
    if best.empty:
        return None
    # Today's labels are unknown. Both adjustments use strictly earlier days.
    adjusted = risk.evidence(best.assign(net_r=np.nan, reason=np.nan), model['prior'])
    ranked = adjusted.sort_values(['score', 'symbol'], ascending=[False, True], kind='stable')
    if setups is not None:
        ranked=ranked.drop_duplicates(['symbol','pair','buy'])
        fits=ranked.pair.map(lambda pair:session_fits(name,minute,pair))
        for candidate in ranked.itertuples():
            symbol = GROUPS[name][int(candidate.symbol)]
            for route in setups[symbol]:
                if (route['state']=='READY' and route['buy']==candidate.buy
                        and charts.pair_for(route['path'])==candidate.pair):
                    route.update(score=float(candidate.score), strategy=op.FAMILIES[int(candidate.strategy)])
                    if not session_fits(name,minute,candidate.pair):
                        route['filter']='SESSION_LIMIT'
        # Keep the best rejection for the audit trail if all windows are shut.
        if fits.any():
            ranked=ranked[fits]
    row = ranked.iloc[0]
    if not math.isfinite(row.floor):
        raise ValueError('Insufficient recent demo observations')
    choice = dict(symbol=GROUPS[name][int(row.symbol)], strategy=int(row.strategy),
                  pair=int(row.pair), distance=int(row.distance), buy=bool(row.buy),
                  manage=int(row.manage), score=float(row.score), raw_score=float(row.base_score))
    if setups is not None:
        # The same model pair can agree on two paths. Prefer the stronger
        # volatility-normalised momentum only when the model score is identical.
        options = [r for r in setups[choice['symbol']] if charts.matches(r, choice, minute)]
        if not options:
            return None
        selected = max(options,key=lambda r: abs(r['momentum']))
        selected['selected'] = True
        choice['setup'] = selected.copy()
    return choice, float(row.floor)
