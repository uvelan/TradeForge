"""Gross-return challengers for the existing walk-forward evaluator."""
import lightgbm as lgb
import numpy as np

from scripts import ai_entries as entries, ai_risk as risk
from scripts.ai_history import digest
from scripts.ai_opportunities import CATEGORIES, INPUTS
from scripts.ai_selector import matrix

LEARNERS = (('gross', 0), ('gross', 1), ('pooled', 0), ('pooled', 1))
PENALIZE_GAPS = True


def targets(frame, exit_id):
    """Downweight bursts of overlapping price paths and split each path's vote."""
    suffix = str(exit_id)
    reward = frame['net_r'+suffix].where(frame['reason'+suffix] != 4, -1.)
    paths = frame.groupby(['symbol', 'minute', 'buy', 'pair']).minute.transform('size')
    share = 1 / paths
    hours = share.groupby([frame.symbol, frame.minute//60]).transform('sum')
    decay = np.exp2((frame.minute-frame.minute.max())/(540*1440))
    weights = share*decay/np.sqrt(hours)
    return reward.to_numpy()+risk.friction(frame), (weights/weights.mean()).to_numpy()


def margins(prediction, frame):
    return prediction - risk.friction(frame) - frame.stress_cost.to_numpy()


def fit(train, early, mode, method, exit_id, path):
    # The compact head pools related setups instead of splitting by family.
    features = [k for k in INPUTS+risk.EXTRA if k not in ('cost_r','spread_r','cost_speed')]
    if method == 'pooled':
        features = ['symbol','pair','buy','hour_sin','hour_cos','trend15','trend60',
                    'trend240','position','bias','eff60','vol_ratio','strength','tick_ratio']
    if mode != entries.GOLD:
        features += entries.RELATIVE
    return train_head(train, early, mode, method, exit_id, path, features)


def train_head(train, early, mode, method, exit_id, path, features):
    y, weights = targets(train, exit_id)
    valid_y, valid_weights = targets(early, exit_id)
    data = lgb.Dataset(matrix(train,features), label=y, weight=weights, feature_name=features,
                       categorical_feature=[k for k in CATEGORIES if k in features])
    valid = lgb.Dataset(matrix(early,features), label=valid_y, weight=valid_weights, reference=data)
    params = dict(objective='regression', metric='l2', learning_rate=.05, num_leaves=7,
                  min_data_in_leaf=max(40,min(600,len(train)//80)), lambda_l2=50,
                  num_threads=3, max_bin=63, seed=1729, deterministic=True, force_col_wise=True,
                  verbosity=-1)
    model = lgb.train(params, data, num_boost_round=90, valid_sets=[valid],
                      callbacks=[lgb.early_stopping(12, verbose=False)])
    model.save_model(str(path))
    return dict(method=method, exit_id=exit_id, params=params, rounds=model.current_iteration(),
                sha256=digest(path), mode=mode)


def decisions(model, spec, rows):
    pred = model.predict(matrix(rows, model.feature_name()), num_threads=3)
    out = rows[['minute','symbol','idx','buy','strategy','pair','distance','regime','stress_cost']].copy()
    out['score'] = margins(pred, rows)
    out['manage'] = spec['exit_id']
    out['extra_slip_r'] = risk.friction(rows)-rows.spread_r.to_numpy()/(1+.5*(rows.cost_r-rows.spread_r).to_numpy())
    out = out.sort_values(['minute','symbol','score'], ascending=[True,True,False],
                          kind='stable').drop_duplicates(['minute','symbol'])
    # Outcomes are attached only after the choice and never enter the model.
    for key in ('net_r','net_bps','held','reason','tie'):
        out[key] = rows.loc[out.index, key+str(spec['exit_id'])]
    return out
