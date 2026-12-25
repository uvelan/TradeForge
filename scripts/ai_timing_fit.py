"""Intraday timing challenger. Clock effects are learned from earlier days only."""
import numpy as np
import pandas as pd

from scripts import ai_cost_fit as cost, ai_entries as entries
from scripts.ai_features import history

PENALIZE_GAPS = True
LEARNERS = (('clock', 0), ('clock', 1))
FEATURES = ['arrival', 'last_move', 'activity', 'spread_jump', 'recent_missing',
            'session_move', 'season', 'minute_sin', 'minute_cos']


def clock_features(rows, t, data):
    i = rows.idx.to_numpy()
    at = rows.minute.to_numpy()
    if (i < 1).any() or not np.array_equal(t[i], at):
        raise ValueError('Clock mismatch')
    direction = np.where(rows.buy, 1., -1.)
    mid = (data['bid_close']+data['ask_close'])*.5
    opening = (data['bid_open']+data['ask_open'])*.5
    spread = data['ask_close']-data['bid_close']
    width = np.maximum(data['bid_high']-data['bid_low'], 1)
    avg = pd.Series(width).rolling(60, min_periods=1).mean().to_numpy()
    volume = pd.Series(data['ticks']).rolling(60, min_periods=1).mean().to_numpy()
    # Completed half-hour return in units of local volatility. A slot can
    # contribute to the same time of day only from the next UTC day onward.
    key = t//30
    first = np.r_[0, np.flatnonzero(np.diff(key))+1]
    last = np.r_[first[1:], len(t)]-1
    signed = (mid[last]-opening[first])/(np.sqrt(30)*avg[last])
    complete = last-first == 29
    block = pd.Series(np.where(complete, signed, np.nan), index=key[first])
    grouped = block.groupby(block.index%48)
    prior = grouped.transform(lambda g: g.shift(1).rolling(126, min_periods=15).mean())
    anchor = np.searchsorted(t, at//1440*1440)
    phase = (at%60)*(2*np.pi/60)
    features = dict(
        arrival=direction*(opening[i]-mid[i-1])/avg[i-1],
        last_move=direction*(mid[i-1]-opening[i-1])/avg[i-1],
        activity=data['ticks'][i-1]/np.maximum(1,volume[i-1]),
        spread_jump=(data['ask_open'][i]-data['bid_open'][i])/np.maximum(1,spread[i-1]),
        recent_missing=240-(i-np.searchsorted(t, at-240)),
        session_move=direction*(opening[i]-opening[anchor])/(avg[i-1]*np.sqrt(np.maximum(1,i-anchor))),
        season=direction*prior.reindex(at//30).fillna(0).to_numpy(),
        minute_sin=np.sin(phase), minute_cos=np.cos(phase))
    return pd.DataFrame(features,index=rows.index,dtype='float32')


def enrich(root, index, rows, symbols):
    for j, symbol in enumerate(symbols):
        piece = rows.loc[rows.symbol==j, ['idx','minute','buy']]
        features = clock_features(piece, *history(root,index,symbol))
        for col in FEATURES:
            if col not in rows:
                rows[col] = np.float32(0)
            rows.loc[piece.index,col] = features[col]


def fit(train, early, mode, method, exit_id, path):
    inputs = ['symbol','pair','buy','hour_sin','hour_cos','weekday','trend15',
              'trend60','trend240','vol_ratio','eff60','coherence']+FEATURES
    if mode != entries.GOLD:
        inputs += entries.RELATIVE
    return cost.train_head(train, early, mode, method, exit_id, path, inputs)


decisions = cost.decisions
