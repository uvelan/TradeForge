"""Causality, model exposure limits and audit checks."""
import numpy as np
import pandas as pd
import pytest

from scripts.ai_risk import book, context, recent_penalty, sizing


def trades():
    return pd.DataFrame(dict(minute=[10,10,35,45,85,155,245,1450],
        score=[.4,.5,.5,.3,.7,.8,.9,.4],symbol=[0,1,2,2,1,0,1,0],
        net_r=[2.,-1.,2.,2.,-1.,2.,2.,1.],held=10,reason=1,pair=0,strategy=0))


def test_empty_or_below_cutoff_book_stays_flat():
    rows = trades()
    assert book(rows.iloc[:0], .1).empty
    assert book(rows.assign(score=-1.), .1).empty


def test_serial_positions_ties_pause_and_daily_stop():
    rows=trades()
    assert book(rows,.1).index.tolist()==[1,4,7]
    rows.loc[1,'reason']=4
    assert book(rows,.1).index.tolist()==[1,7]
    rows.reason=0
    rows.net_r=2
    assert book(rows,.1).index.tolist()==[1,2,4,7]


def test_weekly_limit_and_reset():
    frame=trades().iloc[:6].copy()
    frame.minute=np.array([0,1,2,3,4,7])*1440+4*1440
    frame.net_r=-1
    assert book(frame,.1).index.tolist()==[0,1,2,3,5]


def test_no_use_of_future_or_open_day_pnl():
    frame=trades()
    before=recent_penalty(frame)
    assert np.allclose(before.score.iloc[:7],frame.score.iloc[:7])
    frame.loc[7,'net_r']=-10
    assert np.array_equal(recent_penalty(frame).score,before.score)
    frame.net_r=-1.
    assert recent_penalty(frame).score.iloc[-1]<frame.score.iloc[-1]
    frame.loc[7,'minute']+=50*1440
    assert recent_penalty(frame).score.iloc[-1]==frame.score.iloc[-1]


def test_context_uses_only_entry_quote_and_earlier_closes():
    t=np.arange(350)
    d=dict(bid_close=t+1000,ask_close=t+1003,bid_open=t+999,ask_open=t+1001)
    f=pd.DataFrame(dict(idx=[300],minute=[300],buy=[True],speed=[1.],cost_r=[.1]))
    original=context(f.copy(),t,d)
    d['bid_close'][300:]+=10000
    pd.testing.assert_frame_equal(context(f.copy(),t,d),original)
    d['ask_open'][300]+=10
    assert context(f.copy(),t,d).spread_ratio.iloc[0]>original.spread_ratio.iloc[0]


def test_size_changes_only_after_realized_loss():
    frame=trades()
    frame.minute=np.arange(8)*60
    frame.net_r=-1.
    assert sizing(frame)==dict(total_r=-5.25,drawdown_r=5.25,reduced=5)
    frame.loc[1,'minute']=1
    with pytest.raises(ValueError):
        sizing(frame)
