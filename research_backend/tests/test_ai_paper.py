"""Forward diagnostics must agree with replay at the decision boundary."""
import numpy as np
import pandas as pd
import pytest

from scripts.ai_execution import Costs
from scripts.ai_opportunities import opportunities
from scripts.ai_selector import calibrate


def test_latest_quote_without_future_bar_matches_historical_decision():
    rng = np.random.default_rng(12)
    t = np.arange(600)
    close = 100000 + rng.integers(-40, 41, size=len(t)).cumsum()
    d = dict(ticks=np.full(len(t), 15))
    for side, spread in [('ask', 2), ('bid', 0)]:
        opening = np.r_[close[0], close[:-1]]
        for k, v in dict(open=opening, close=close, high=np.maximum(opening, close)+10,
                         low=np.minimum(opening, close)-10).items():
            d[side+'_'+k] = v+spread
    past = opportunities('EURUSD', 0, 0, t, d, t, d, Costs(), 0, balanced=True)
    at = int(past.minute.max())
    data = {k: v[:at+1].copy() for k, v in d.items()}
    data['bid_high'][-1] += 5000
    live = opportunities('EURUSD', 0, 0, t[:at+1], data, t[:at+1], data, Costs(), 0,
                         balanced=True, decision_minute=at)
    pd.testing.assert_frame_equal(live, past[past.minute == at].reset_index(drop=True))


def test_calibration_rejects_one_dominant_period():
    sample = pd.DataFrame(dict(minute=(np.arange(100)*365//100+1)*1440, symbol=0, score=.1,
                               held=1, reason=0, extra_slip_r=.001,
                               net_r=np.repeat([.02, .02, -.2, 2.], 25)))
    _, passed, trials = calibrate(sample, True, first_day=0, reference=sample, mode='downside')
    assert not passed and all(t['score'] < 0 for t in trials)


def evidence(buy=True):
    return dict(symbol='EURUSD', path=[15,5,1], momentum_end=-15, confirmed=0, trigger=1,
                expires=5, state='READY', buy=buy, zone='Break retest', momentum=1 if buy else -1,
                lower=99980 if buy else 99990, upper=100010 if buy else 100020)


def pending(buy=True):
    return dict(symbol='EURUSD', buy=buy, distance=100, decided_ms=65000,
                pair=0, setup=evidence(buy), expiry=31, manage=1, state='PENDING')


@pytest.mark.parametrize('buy', [True, False])
def test_paper_waits_for_later_tick_then_uses_executable_side_and_slip(buy):
    from scripts.ai_paper import advance
    p = pending(buy)
    advance(p, [(65000, 100000, 100002)], 65001)
    assert p['state'] == 'PENDING'
    advance(p, [(65200, 100000, 100002)], 65300)
    assert p['entry'] == (100003 if buy else 99999)
    bid = p['stop'] if buy else p['stop']-2
    advance(p, [(65500, bid, bid+2)], 65600)
    assert p['state'] == 'STOP' and p['net_r'] == -1


def test_paper_rejects_stale_entries_and_missing_exits():
    from scripts.ai_paper import advance
    p = pending()
    advance(p, [(65100, 100000, 100002)], 80000)
    assert p['state'] == 'EXPIRED'
    p = pending()
    advance(p, [(65200, 100000, 100002)], 65300)
    advance(p, [(130000, 100500, 100502)], 131000)
    assert p['state'] == 'UNPRICED' and 'net_r' not in p


def test_protection_moves_only_on_following_minute():
    from scripts.ai_paper import advance
    p = pending()
    advance(p, [(65200, 100000, 100002), (65500, 100120, 100122)], 65600)
    assert p['stop'] == 99903
    advance(p, [(120000, 100004, 100006)], 120100)
    assert p['state'] == 'PROTECTED' and p['net_r'] == 0


def test_paper_ineligible_model_is_isolated_and_requires_both_thresholds():
    from scripts.ai_paper import decide as admit
    def decide(*args):
        return admit(*args,bid=100000,ask=100002)
    choice = dict(symbol='EURUSD', buy=True, distance=100, pair=0, manage=1,
                  score=.04, strategy=1, setup=evidence())
    config = dict(cutoff=.03, eligible=False)
    result = decide('Forex', choice, config, .05, [], 65000, 61000)
    assert result['state'] == 'BELOW_FLOOR'
    result = decide('Forex', choice, config, .02, [], 65000, 61000)
    assert result['state'] == 'PENDING' and result['diagnostic_only'] and not result['order_authority']
    assert decide('Forex', choice, config, .02, [result], 66000, 61000)['state'] == 'BUSY'
    assert decide('Forex', choice, config, .02, [], 76000, 61000)['state'] == 'STALE'
    assert decide('Forex', choice, config, .02, [], 121000, 119000)['state'] == 'STALE'
    assert decide('Forex', choice, config, .02, [dict(result, state='STOP', net_r=-2, closed_ms=64000)],
                  66000, 61000)['state'] == 'LOSS_LIMIT'


def test_diagnostic_scan_defers_fill_and_preserves_cutoffs(monkeypatch):
    from scripts import ai_live_paper as live
    from scripts.ai_paper_report import report
    ledger = []
    choice = dict(symbol='EURUSD', strategy=0, pair=0, distance=100, buy=True, manage=0, score=.04)
    models = dict(Forex=dict(meta=dict(holdout=dict(eligible=False, cutoff=.03))))
    monkeypatch.setattr(live, 'snapshot', lambda *_: ({}, {'EURUSD': dict(at=63000,bid=100000,ask=100002)}))
    monkeypatch.setattr(live.charts, 'evaluate', lambda *_: {'EURUSD':[evidence()]})
    choice['setup'] = evidence()
    monkeypatch.setattr(live, 'forecast', lambda *_: (choice, .02))
    monkeypatch.setattr(live, 'check_terminal', lambda _: None)
    monkeypatch.setattr(live, 'clock', lambda: 65000)
    row = live.scan(None, models, {}, ledger, 64000)
    assert row['models']['Forex']['state'] == 'PENDING'
    assert len(ledger) == 1 and 'entry' not in ledger[0]
    monkeypatch.setattr(live, 'ticks', lambda *_: np.array([[65200], [100000], [100002]]))
    live.monitor(None, ledger, 65400)
    assert ledger[0]['state'] == 'OPEN' and ledger[0]['entry'] == 100003
    assert row['models']['Forex']['state'] == 'PENDING'
    page = report(dict(scans=[row], trades=ledger, updated_ms=65400, end_ms=150000, status='MONITORING'))
    assert '1 paper fills' in page and '1.00003' in page and 'No broker orders' in page
    monkeypatch.setattr(live, 'clock', lambda: 125000)
    assert live.scan(None, models, {}, [], 64000) is None


def test_no_setup_is_not_a_fill_and_forecast_does_not_need_outcome_labels(monkeypatch):
    from scripts import ai_forward as forward
    history = pd.DataFrame(dict(minute=np.arange(20)*1440, pair=0, strategy=0,
                                reason=0, score=.05, net_r=.04))
    model = dict(prior=history)
    monkeypatch.setattr(forward, 'candidates', lambda *_: pd.DataFrame())
    assert forward.forecast('Gold', model, {}, 20*1440) is None
    current = pd.DataFrame([dict(minute=20*1440, pair=0, strategy=0, symbol=0, buy=True,
                                 distance=2500, manage=1, score=.09)])
    monkeypatch.setattr(forward, 'candidates', lambda *_: current)
    row, floor = forward.forecast('Gold', model, {}, 20*1440)
    assert row['symbol'] == 'XAUUSD' and row['score'] < row['raw_score']
    assert 0 < floor < .05


def test_unavailable_feed_and_crossed_market_do_not_supply_ticks():
    from types import SimpleNamespace
    from scripts.ai_live_paper import ticks
    from scripts.midnight_archive import FeedChanged
    mt = SimpleNamespace(account_info=lambda: SimpleNamespace(server='other'))
    with pytest.raises(FeedChanged):
        ticks(mt, 'EURUSD', 0, 1000)
    mt.account_info = lambda: SimpleNamespace(server='MetaQuotes-Demo')
    mt.terminal_info = lambda: SimpleNamespace(connected=True)
    mt.COPY_TICKS_ALL = 1
    mt.copy_ticks_range = lambda s, a, b, mode: dict(time_msc=np.array([int(a.timestamp()*1000)]),
                                                   bid=np.array([2.]), ask=np.array([1.]))
    with pytest.raises(ValueError, match='Invalid tick'):
        ticks(mt, 'EURUSD', 0, 1000)


@pytest.mark.parametrize('flag,value',[('diagnostic_only',False),('order_authority',True)])
def test_session_rejects_non_diagnostic_books_before_writing(tmp_path,monkeypatch,flag,value):
    import json
    from scripts import ai_live_paper as live
    monkeypatch.setattr(live,'restore',lambda:('run',{}))
    book=dict(run='run',feed=live.FEED,diagnostic_only=True,order_authority=False,trades=[],scans=[])
    book[flag]=value
    path=tmp_path/'book.json'
    original=json.dumps(book)
    path.write_text(original)
    with pytest.raises(ValueError,match='Paper book'):
        live.session(None,tmp_path,65000)
    assert path.read_text()==original


def test_follow_respects_weekends_manual_stop_and_does_not_duplicate_live_book(tmp_path):
    from datetime import UTC, datetime
    from scripts.ai_live_paper import next_session
    def ms(day, hour):
        return int(datetime(2026,12,day,hour,tzinfo=UTC).timestamp()*1000)
    assert next_session(tmp_path, ms(21,9)) == 'START'
    assert next_session(tmp_path, ms(20,9)) == 'WAIT'
    assert next_session(tmp_path, ms(21,21)) == 'WAIT'
    (tmp_path/'book.json').write_text('{"end_ms":'+str(ms(21,21))+'}')
    assert next_session(tmp_path, ms(21,12)) == 'WAIT'
    assert next_session(tmp_path, ms(22,3)) == 'START'
    (tmp_path/'book.json').write_text('{"status":"STOPPED","end_ms":'+str(ms(21,21))+'}')
    assert next_session(tmp_path, ms(21,12)) == 'START'
    (tmp_path/'stop').touch()
    assert next_session(tmp_path, ms(22,3)) == 'STOP'
